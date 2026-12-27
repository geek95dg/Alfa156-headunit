"""Supervisor of the K-Line link to the real engine ECU.

The ECU sleeps whenever the ignition is off, which is the normal state when
the headunit boots, so one attempt at start-up is not enough. This thread
opens the adapter, wakes the ECU, polls it until it goes silent and then
starts over, waiting longer after each failure.
"""

import threading
from typing import Optional

from src.core.logger import get_logger
from src.obd.edc15c7 import EDC15C7Reader, load_live_pids
from src.obd.kline import BAUD_RATE, KLine, KLineBaudError
from src.obd.kwp2000 import ECU_ADDRESS, KWP2000

log = get_logger("obd.link")


class ObdLink:
    """Owns the K-Line: connect, poll, reconnect."""

    RETRY_MIN_S = 5.0
    RETRY_MAX_S = 30.0      # longest wait after the ignition comes on

    def __init__(self, kwp: KWP2000, reader: EDC15C7Reader,
                 try_fast_init: bool = False) -> None:
        self.kwp = kwp
        self.kline = kwp.kline
        self.reader = reader
        self.try_fast_init = try_fast_init
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._last_problem = ""

    @classmethod
    def from_config(cls, config, event_bus) -> "ObdLink":
        # Platform-specific port key first (port_x86 for the M910q USB
        # adapter), then the generic port_opi.
        port = config.get(f"serial.kline.port_{config.platform}",
                          config.get("serial.kline.port_opi", "/dev/ttyS3"))
        kline = KLine(port, baudrate=config.get("serial.kline.baudrate", BAUD_RATE),
                      echo=True)
        kwp = KWP2000(kline, ecu_address=config.get("serial.kline.ecu_address", ECU_ADDRESS))
        pids = load_live_pids(config.get("obd.pids"))
        if not pids:
            log.warning("OBD: obd.pids jest puste — działa tylko odczyt błędów "
                        "(docs/KLINE_SNIFFING.md §5)")
        return cls(kwp, EDC15C7Reader(kwp, event_bus, live_pids=pids),
                   try_fast_init=config.get("obd.fast_init", False) is True)

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="obd-link", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=5)

    def _problem(self, text: str) -> bool:
        """Log a problem once, not on every retry. Always returns False."""
        if text != self._last_problem:
            self._last_problem = text
            log.warning("OBD: %s — ponawiam w tle", text)
        return False

    def connect(self) -> bool:
        """One attempt: open the port, wake the ECU, start a session."""
        try:
            self.kline.open()
        except KLineBaudError as exc:
            return self._problem(f"{self.kline.port}: {exc}")
        except Exception as exc:    # adapter unplugged, no permission...
            return self._problem(f"nie mogę otworzyć {self.kline.port}: {exc}")

        awake = self.try_fast_init and self.kwp.init_fast(wake_up=True)
        if not awake and not self.kline.five_baud_init(self.kwp.ecu_address):
            return self._problem(
                "sterownik silnika nie odpowiada "
                f"(adres 0x{self.kwp.ecu_address:02X}, {self.kline.last_failure}); "
                "przy wyłączonym zapłonie to normalne")

        # startCommunication already opened the default session; MES asks this
        # ECU for no other, so neither do we.
        if awake:
            self._last_problem = ""
            log.info("OBD: połączono ze sterownikiem na %s", self.kline.port)
            return True

        # Some ECUs refuse an explicit session: the default one is then
        # already open. Only silence means that there is no link.
        if not self.kwp.start_session() and self.kwp.last_nrc is None:
            return self._problem("sterownik nie odpowiada na startDiagnosticSession")
        self._last_problem = ""
        log.info("OBD: połączono ze sterownikiem na %s", self.kline.port)
        return True

    def _run(self) -> None:
        delay = self.RETRY_MIN_S
        while not self._stop.is_set():
            try:
                if self.connect():
                    delay = self.RETRY_MIN_S
                    self.reader.drop_dtc_requests()
                    self.reader.poll_until_lost(lambda: not self._stop.is_set())
                    if not self._stop.is_set():
                        log.info("OBD: sterownik zamilkł (zapłon?) — łączę ponownie")
            except Exception as exc:    # e.g. adapter pulled out while polling
                self._problem(f"łącze przerwane: {exc}")
            finally:
                try:
                    self.kline.close()
                except Exception:
                    log.debug("K-Line close failed", exc_info=True)
            self._stop.wait(delay)
            delay = min(delay * 2, self.RETRY_MAX_S)
