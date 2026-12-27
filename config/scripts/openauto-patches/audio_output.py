#!/usr/bin/env python3
"""BCM patch for openDsh autoapp: no stale audio after a stop, bounded delay.

Upstream ``QtAudioOutput`` plays from ``SequentialBuffer`` (a 30 MB ring
buffer, data the phone already sent). On a channel *stop indication*
``AudioService`` calls ``suspend()`` (``QAudioOutput::suspend`` = pulse
cork), and whatever is still buffered stays there:

* assistant (SPEECH_AUDIO, mono 16 kHz): the phone sends the reply faster
  than real time, so when it says "stop" the end of the answer is still in
  the buffer. It is cut off ("poszatkowana" odpowiedź) and plays at the
  START of the next answer. Every session leaves more behind;
* music (MEDIA_AUDIO, stereo 48 kHz): after the assistant the old song
  carries on from the buffer while the screen already shows the new one.

Nothing limits the buffer either: whatever builds up (bursts over Wi-Fi,
clock drift phone vs sound card) stays as extra delay for the whole drive.

This patch (drive logs 2026-12-17/18, no PipeWire xruns, Wi-Fi fine):

* mono outputs (assistant, system sounds): a stop indication no longer
  suspends — the buffered tail plays to its end, nothing is left for the
  next answer;
* the stereo output (music): a stop indication stops the stream and drops
  the buffered rest, so playback after the assistant starts fresh;
* music backlog above ``BCM_AA_MEDIA_MAX_MS`` (default 2000 ms; 0 = off)
  is trimmed to ``BCM_AA_MEDIA_KEEP_MS`` (default 500 ms), whole frames
  only;
* every 30 s autoapp logs one line BCM's drive log keeps:
      [QtAudioOutput] BCM media backlog: min <a> ms, max <b> ms, dropped <c> ms
* jitter buffer (drive log 2026-12-21: the phone keeps only 42–128 ms of
  music ahead, one Wi-Fi hiccup = an audible gap): playback starts — and
  after running dry, restarts — only once ``BCM_AA_MEDIA_PREBUF_MS``
  (default 500 ms; speech ``BCM_AA_SPEECH_PREBUF_MS``, 150 ms) is
  buffered, or after twice that time at most (a short tail still plays).
  The 30 s log line counts the gaps: ``..., underruns <n>``;
* the stream to PipeWire never runs dry. Qt (pulse, no buffer size set)
  only keeps 250 ms there while PipeWire takes 8192 frames (171 ms) at a
  time. Measured with the real class and PipeWire: once the phone's data
  came unevenly (0–80 ms late), short bits of sound alternated with long
  silence and it did not recover — "szatkowanie", with the jitter buffer
  too, as that one returned nothing while it was filling up. Now a read always
  gets a full answer: sound, or silence while the buffer fills. The
  PipeWire side is kept at ``BCM_AA_OUTPUT_MS`` (default 400 ms), which
  also covers a busy Qt main thread. The log line adds the longest pause
  between two reads: ``..., longest read pause <n> ms``;
* microphone (``QtAudioInput``): upstream reads one 2056-byte chunk only
  on ``readyRead`` and only while a read is pending. Sound recorded while
  the previous chunk was still being sent waits for the NEXT readyRead, so
  the phone gets the voice late and in pieces, and an empty read went out
  as an empty packet. Now a new read request picks up what is already
  waiting at once, and an empty read keeps the request for later.

Usage (install-openauto.sh):  python3 audio_output.py <openauto source dir>
Idempotent (marker ``BCM_AUDIO_BACKLOG``); exits non-zero when upstream
changed and an anchor is gone, so the build never goes on half-patched.
"""

import sys
from pathlib import Path

MARKER = "BCM_AUDIO_BACKLOG"

BUF_HPP = Path("include/openauto/Projection/SequentialBuffer.hpp")
BUF_CPP = Path("openauto/Projection/SequentialBuffer.cpp")
OUT_CPP = Path("openauto/Projection/QtAudioOutput.cpp")
IN_CPP = Path("openauto/Projection/QtAudioInput.cpp")

# ── SequentialBuffer.hpp: two public helpers ────────────────────────────────
HPP_ANCHOR = "    bool open(OpenMode mode) override;\n"
HPP_ADD = (
    "    /* BCM_AUDIO_BACKLOG (config/scripts/openauto-patches/audio_output.py) */\n"
    "    qint64 bcmBacklog() const;\n"
    "    qint64 bcmDropOldest(qint64 keepBytes, qint64 frameBytes);\n"
    "    void bcmSetPrebuffer(qint64 bytes, qint64 maxWaitMs);\n"
    "    qint64 bcmTakeUnderruns();\n"
    "    qint64 bcmTakeLongestReadPauseMs();\n"
)
HPP_PRIVATE_ANCHOR = "    mutable std::mutex mutex_;\n"
HPP_PRIVATE_ADD = (
    "    /* BCM_AUDIO_BACKLOG: jitter buffer */\n"
    "    qint64 bcmPrebuf_ = 0;\n"
    "    qint64 bcmMaxWaitMs_ = 0;\n"
    "    bool bcmPriming_ = true;\n"
    "    std::chrono::steady_clock::time_point bcmPrimeSince_{};\n"
    "    qint64 bcmUnderruns_ = 0;\n"
    "    std::chrono::steady_clock::time_point bcmLastRead_{};\n"
    "    qint64 bcmReadPauseMs_ = 0;\n"
)
HPP_INCLUDE_ANCHOR = "#include <mutex>\n"

# ── SequentialBuffer.cpp: their bodies (under the buffer's own mutex) ───────
CPP_ANCHOR = "qint64 SequentialBuffer::bytesAvailable() const\n"
CPP_ADD = '''/* BCM_AUDIO_BACKLOG: bytes waiting to be played (config/scripts/openauto-patches/audio_output.py) */
qint64 SequentialBuffer::bcmBacklog() const
{
    std::lock_guard<decltype(mutex_)> lock(mutex_);

    return static_cast<qint64>(data_.size());
}

/* BCM_AUDIO_BACKLOG: drop the oldest bytes so at most keepBytes stay; only
   whole frames (frameBytes), so channels never swap. Returns bytes dropped. */
qint64 SequentialBuffer::bcmDropOldest(qint64 keepBytes, qint64 frameBytes)
{
    std::lock_guard<decltype(mutex_)> lock(mutex_);

    const qint64 size = static_cast<qint64>(data_.size());
    if(keepBytes < 0)
    {
        keepBytes = 0;
    }
    if(size == 0)
    {
        bcmPriming_ = true;   /* already played out: the next start prebuffers too */
    }
    if(size <= keepBytes)
    {
        return 0;
    }
    qint64 drop = size - keepBytes;
    if(frameBytes > 1)
    {
        drop -= drop % frameBytes;
    }
    if(drop > 0)
    {
        data_.erase_begin(static_cast<size_t>(drop));
    }
    if(data_.empty())
    {
        bcmPriming_ = true;   /* fresh start: prebuffer again, not an underrun */
    }
    return drop;
}

/* BCM_AUDIO_BACKLOG: jitter buffer — reads return silence until `bytes` are
   buffered (or maxWaitMs passed since the first byte), at start and after
   the buffer ran dry. 0 = off (upstream behaviour). */
void SequentialBuffer::bcmSetPrebuffer(qint64 bytes, qint64 maxWaitMs)
{
    std::lock_guard<decltype(mutex_)> lock(mutex_);

    bcmPrebuf_ = std::max<qint64>(0, bytes);
    bcmMaxWaitMs_ = std::max<qint64>(0, maxWaitMs);
    bcmPriming_ = true;
    bcmPrimeSince_ = std::chrono::steady_clock::now();
}

/* BCM_AUDIO_BACKLOG: how many times playback ran dry since the last call. */
qint64 SequentialBuffer::bcmTakeUnderruns()
{
    std::lock_guard<decltype(mutex_)> lock(mutex_);

    const qint64 n = bcmUnderruns_;
    bcmUnderruns_ = 0;
    return n;
}

/* BCM_AUDIO_BACKLOG: longest time between two reads while playing (a busy Qt
   main thread) since the last call. */
qint64 SequentialBuffer::bcmTakeLongestReadPauseMs()
{
    std::lock_guard<decltype(mutex_)> lock(mutex_);

    const qint64 ms = bcmReadPauseMs_;
    bcmReadPauseMs_ = 0;
    return ms;
}

'''

CPP_WRITE_OLD = "    data_.insert(data_.end(), data, data + len);\n"
CPP_WRITE_NEW = (
    "    /* BCM_AUDIO_BACKLOG: the prebuffer wait counts from the first byte */\n"
    "    if(bcmPriming_ && data_.empty())\n"
    "    {\n"
    "        bcmPrimeSince_ = std::chrono::steady_clock::now();\n"
    "    }\n"
) + CPP_WRITE_OLD

CPP_READ_OLD = """    std::lock_guard<decltype(mutex_)> lock(mutex_);

    if(data_.empty())
    {
        return 0;
    }

    const auto len = std::min<size_t>(maxlen, data_.size());
"""

CPP_READ_NEW = """    std::lock_guard<decltype(mutex_)> lock(mutex_);

    /* BCM_AUDIO_BACKLOG: jitter buffer (bcmSetPrebuffer). Every read is
       answered in full, with silence where there is no sound: PipeWire takes
       171 ms slices and chops the music when the stream cannot fill them. */
    if(bcmPrebuf_ > 0 && maxlen > 0)
    {
        const auto now = std::chrono::steady_clock::now();
        if(!bcmPriming_)
        {
            bcmReadPauseMs_ = std::max<qint64>(bcmReadPauseMs_,
                std::chrono::duration_cast<std::chrono::milliseconds>(now - bcmLastRead_).count());
        }
        bcmLastRead_ = now;

        if(bcmPriming_)
        {
            if(data_.empty()
               || (static_cast<qint64>(data_.size()) < bcmPrebuf_
                   && now - bcmPrimeSince_ < std::chrono::milliseconds(bcmMaxWaitMs_)))
            {
                std::fill(data, data + maxlen, 0);
                return maxlen;
            }
            bcmPriming_ = false;
        }

        const auto have = std::min<size_t>(maxlen, data_.size());
        std::copy(data_.begin(), data_.begin() + have, data);
        data_.erase_begin(have);
        if(static_cast<qint64>(have) < maxlen)
        {
            std::fill(data + have, data + maxlen, 0);
            bcmPriming_ = true;   /* ran dry: collect a reserve again */
            ++bcmUnderruns_;
        }
        return maxlen;
    }

    if(data_.empty())
    {
        return 0;
    }

    const auto len = std::min<size_t>(maxlen, data_.size());
"""

# ── QtAudioOutput.cpp: write() and onSuspendPlayback() ──────────────────────
OUT_INCLUDE_ANCHOR = '#include "OpenautoLog.hpp"\n'
OUT_INCLUDES = "#include <algorithm>\n#include <chrono>\n#include <cstdlib>\n"

WRITE_OLD = '''void QtAudioOutput::write(aasdk::messenger::Timestamp::ValueType, const aasdk::common::DataConstBuffer& buffer)
{
    audioBuffer_.write(reinterpret_cast<const char*>(buffer.cdata), buffer.size);
}
'''

WRITE_NEW = '''void QtAudioOutput::write(aasdk::messenger::Timestamp::ValueType, const aasdk::common::DataConstBuffer& buffer)
{
    audioBuffer_.write(reinterpret_cast<const char*>(buffer.cdata), buffer.size);

    /* BCM_AUDIO_BACKLOG: music only (the one stereo output) — bound the delay
       and log it. Speech comes in bursts faster than real time: never trimmed. */
    if(audioFormat_.channelCount() != 2)
    {
        return;
    }
    const qint64 frameBytes = static_cast<qint64>(audioFormat_.channelCount()) * (audioFormat_.sampleSize() / 8);
    const qint64 bytesPerMs = static_cast<qint64>(audioFormat_.sampleRate()) * frameBytes / 1000;
    if(frameBytes <= 0 || bytesPerMs <= 0)
    {
        return;
    }
    static const qint64 bcmMaxMs = [] {
        const char* v = std::getenv("BCM_AA_MEDIA_MAX_MS");
        return (v != nullptr && *v != '\\0') ? std::max<qint64>(0, std::atoll(v)) : 2000;
    }();
    static const qint64 bcmKeepMs = [] {
        const char* v = std::getenv("BCM_AA_MEDIA_KEEP_MS");
        return (v != nullptr && *v != '\\0') ? std::max<qint64>(0, std::atoll(v)) : 500;
    }();
    static qint64 bcmMinMs = -1;
    static qint64 bcmMaxSeenMs = 0;
    static qint64 bcmDroppedBytes = 0;
    static auto bcmSince = std::chrono::steady_clock::now();

    const qint64 backlogMs = audioBuffer_.bcmBacklog() / bytesPerMs;
    bcmMinMs = bcmMinMs < 0 ? backlogMs : std::min(bcmMinMs, backlogMs);
    bcmMaxSeenMs = std::max(bcmMaxSeenMs, backlogMs);
    if(bcmMaxMs > 0 && backlogMs > bcmMaxMs)
    {
        bcmDroppedBytes += audioBuffer_.bcmDropOldest(std::min(bcmKeepMs, bcmMaxMs) * bytesPerMs, frameBytes);
    }

    const auto now = std::chrono::steady_clock::now();
    if(now - bcmSince >= std::chrono::seconds(30))
    {
        OPENAUTO_LOG(info) << "[QtAudioOutput] BCM media backlog: min " << bcmMinMs
                           << " ms, max " << bcmMaxSeenMs
                           << " ms, dropped " << (bcmDroppedBytes / bytesPerMs) << " ms"
                           << ", underruns " << audioBuffer_.bcmTakeUnderruns()
                           << ", longest read pause " << audioBuffer_.bcmTakeLongestReadPauseMs() << " ms";
        bcmMinMs = -1;
        bcmMaxSeenMs = 0;
        bcmDroppedBytes = 0;
        bcmSince = now;
    }
}
'''

OPEN_OLD = '''bool QtAudioOutput::open()
{
    return audioBuffer_.open(QIODevice::ReadWrite);
}
'''

OPEN_NEW = '''bool QtAudioOutput::open()
{
    /* BCM_AUDIO_BACKLOG: jitter buffer — music 500 ms, speech/system 150 ms
       (env BCM_AA_MEDIA_PREBUF_MS / BCM_AA_SPEECH_PREBUF_MS, 0 = off). */
    const bool bcmMedia = audioFormat_.channelCount() == 2;
    const char* bcmEnv = std::getenv(bcmMedia ? "BCM_AA_MEDIA_PREBUF_MS" : "BCM_AA_SPEECH_PREBUF_MS");
    const qint64 bcmPrebufMs = (bcmEnv != nullptr && *bcmEnv != '\\0')
        ? std::max<qint64>(0, std::atoll(bcmEnv)) : (bcmMedia ? 500 : 150);
    const qint64 bcmBytesPerMs = static_cast<qint64>(audioFormat_.sampleRate())
        * audioFormat_.channelCount() * (audioFormat_.sampleSize() / 8) / 1000;
    const qint64 bcmFrame = static_cast<qint64>(audioFormat_.channelCount()) * (audioFormat_.sampleSize() / 8);
    qint64 bcmPrebufBytes = bcmPrebufMs * bcmBytesPerMs;
    if(bcmFrame > 1)
    {
        bcmPrebufBytes -= bcmPrebufBytes % bcmFrame;
    }
    audioBuffer_.bcmSetPrebuffer(bcmPrebufBytes, 2 * bcmPrebufMs);
    OPENAUTO_LOG(info) << "[QtAudioOutput] BCM jitter buffer: " << bcmPrebufMs << " ms ("
                       << audioFormat_.channelCount() << " ch, " << audioFormat_.sampleRate() << " Hz)";

    /* Unbuffered: QIODevice would otherwise read 16 KB ahead (85 ms of music). */
    return audioBuffer_.open(QIODevice::ReadWrite | QIODevice::Unbuffered);
}
'''

START_OLD = """        audioOutput_->start(&audioBuffer_);
"""

START_NEW = """        /* BCM_AUDIO_BACKLOG: sound kept on the PipeWire side. Set before every
           start: Qt overwrites the value with the one the server granted. */
        static const qint64 bcmOutputMs = [] {
            const char* v = std::getenv("BCM_AA_OUTPUT_MS");
            return (v != nullptr && *v != '\\0') ? std::max<qint64>(0, std::min<qint64>(2000, std::atoll(v))) : 400;
        }();
        if(bcmOutputMs > 0)
        {
            audioOutput_->setBufferSize(audioFormat_.bytesForDuration(bcmOutputMs * 1000));
        }
        audioOutput_->start(&audioBuffer_);
"""

SUSPEND_OLD = '''void QtAudioOutput::onSuspendPlayback()
{
    audioOutput_->suspend();
}
'''

SUSPEND_NEW = '''void QtAudioOutput::onSuspendPlayback()
{
    /* BCM_AUDIO_BACKLOG: a stop indication from the phone.
       Music (stereo): stop and forget the rest — after the assistant the
       stream restarts fresh instead of finishing the previous song.
       Assistant / system sounds (mono): keep playing — the buffered end of
       the answer plays out now instead of opening the next answer. */
    if(audioFormat_.channelCount() == 2)
    {
        if(playbackStarted_)
        {
            audioOutput_->stop();
            playbackStarted_ = false;
        }
        const qint64 frameBytes = static_cast<qint64>(audioFormat_.channelCount()) * (audioFormat_.sampleSize() / 8);
        audioBuffer_.bcmDropOldest(0, frameBytes);
    }
}
'''


# ── QtAudioInput.cpp: read() and onReadyRead() ─────────────────────────────
IN_READ_OLD = """    else
    {
        readPromise_ = std::move(promise);
    }
}
"""

IN_READ_NEW = """    else
    {
        readPromise_ = std::move(promise);
        /* BCM_AUDIO_BACKLOG: sound may already be waiting (recorded while the
           previous chunk was being sent) — read it now, not at the next readyRead. */
        QMetaObject::invokeMethod(this, "onReadyRead", Qt::QueuedConnection);
    }
}
"""

IN_EMPTY_OLD = """    if(readSize != -1)
    {
        data.resize(readSize);
"""

IN_EMPTY_NEW = """    if(readSize == 0)
    {
        /* BCM_AUDIO_BACKLOG: nothing recorded yet — keep the request for the
           next readyRead instead of sending an empty packet. */
        return;
    }

""" + IN_EMPTY_OLD


def _replace_once(text: str, old: str, new: str, what: str) -> str:
    if text.count(old) != 1:
        raise ValueError(f"{what}: anchor not found exactly once")
    return text.replace(old, new, 1)


def patch_buffer_hpp(text: str) -> str:
    if MARKER in text:
        return text
    text = _replace_once(text, HPP_ANCHOR, HPP_ANCHOR + HPP_ADD, "SequentialBuffer.hpp")
    text = _replace_once(text, HPP_PRIVATE_ANCHOR, HPP_PRIVATE_ANCHOR + HPP_PRIVATE_ADD,
                         "SequentialBuffer.hpp private")
    return _replace_once(text, HPP_INCLUDE_ANCHOR, HPP_INCLUDE_ANCHOR + "#include <chrono>\n",
                         "SequentialBuffer.hpp include")


def patch_buffer_cpp(text: str) -> str:
    if MARKER in text:
        return text
    text = _replace_once(text, CPP_READ_OLD, CPP_READ_NEW, "SequentialBuffer::readData")
    text = _replace_once(text, CPP_WRITE_OLD, CPP_WRITE_NEW, "SequentialBuffer::writeData")
    return _replace_once(text, CPP_ANCHOR, CPP_ADD + CPP_ANCHOR, "SequentialBuffer.cpp")


def patch_output_cpp(text: str) -> str:
    if MARKER in text:
        return text
    text = _replace_once(text, OPEN_OLD, OPEN_NEW, "QtAudioOutput::open")
    text = _replace_once(text, WRITE_OLD, WRITE_NEW, "QtAudioOutput::write")
    text = _replace_once(text, START_OLD, START_NEW, "QtAudioOutput::onStartPlayback")
    text = _replace_once(text, SUSPEND_OLD, SUSPEND_NEW, "QtAudioOutput::onSuspendPlayback")
    return _replace_once(text, OUT_INCLUDE_ANCHOR, OUT_INCLUDE_ANCHOR + OUT_INCLUDES,
                         "QtAudioOutput.cpp include")


def patch_input_cpp(text: str) -> str:
    if MARKER in text:
        return text
    text = _replace_once(text, IN_READ_OLD, IN_READ_NEW, "QtAudioInput::read")
    return _replace_once(text, IN_EMPTY_OLD, IN_EMPTY_NEW, "QtAudioInput::onReadyRead")


PATCHES = ((BUF_HPP, patch_buffer_hpp), (BUF_CPP, patch_buffer_cpp),
           (OUT_CPP, patch_output_cpp), (IN_CPP, patch_input_cpp))


def main(argv: list) -> int:
    if len(argv) != 2:
        print(__doc__.strip().splitlines()[0], file=sys.stderr)
        print("usage: audio_output.py <openauto source dir>", file=sys.stderr)
        return 2
    root = Path(argv[1])
    # All files are read and patched in memory first: nothing is written
    # unless every anchor matched (no half-patched tree).
    results = []
    for rel, fn in PATCHES:
        path = root / rel
        try:
            text = path.read_text(encoding="utf-8")
        except OSError as e:
            print(f"audio_output: cannot read {path}: {e}", file=sys.stderr)
            return 1
        try:
            results.append((path, text, fn(text)))
        except ValueError as e:
            print(f"audio_output: upstream changed, patch NOT applied ({path}): {e}",
                  file=sys.stderr)
            return 1
    changed = 0
    for path, old, new in results:
        if new != old:
            path.write_text(new, encoding="utf-8")
            changed += 1
    print(f"audio_output: {'applied' if changed else 'already applied'} ({root})")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
