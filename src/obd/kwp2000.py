"""KWP2000 protocol layer — ISO 14230 diagnostic services.

Implements the application-layer KWP2000 services used to communicate
with the Bosch EDC15C7 ECU: startDiagnosticSession, readDataByLocalIdentifier,
testerPresent (keepAlive), and stopDiagnosticSession.
"""

import time
from typing import Optional

from src.core.logger import get_logger
from src.obd.kline import P3_MIN, KLine, header_layout

log = get_logger("obd.kwp2000")

# KWP2000 Service IDs (SID)
SID_START_DIAG_SESSION = 0x10
SID_STOP_DIAG_SESSION = 0x20
SID_TESTER_PRESENT = 0x3E
SID_READ_DATA_BY_LOCAL_ID = 0x21
SID_READ_DATA_BY_COMMON_ID = 0x22
SID_READ_DTC_BY_STATUS = 0x18
SID_CLEAR_DIAG_INFO = 0x14
SID_READ_ECU_ID = 0x1A
SID_START_COMMUNICATION = 0x81

# readDTCByStatus request parameters (ISO 14230-3)
DTC_STATUS_ALL = 0x02        # "all identified DTCs"
DTC_GROUP_ALL = 0xFF00       # all DTC groups
DTC_GROUP_POWERTRAIN = 0x0000   # P codes only

# Positive response = SID + 0x40
POSITIVE_RESPONSE_OFFSET = 0x40

# Negative response codes that are not a final "no"
NRC_BUSY_REPEAT = 0x21       # ask again
NRC_PENDING = 0x78           # wait, the real answer is on its way
P3_MAX = 5.0                 # longest wait for an announced answer
BUSY_RETRIES = 3

# Diagnostic session types
DIAG_SESSION_DEFAULT = 0x81
DIAG_SESSION_EXTENDED = 0x89

# KWP2000 addressing (Bosch EDC15C7)
TESTER_ADDRESS = 0xF1  # Diagnostic tester
ECU_ADDRESS = 0x01      # Engine ECU


def _build_message(target: int, source: int, data: bytes) -> bytes:
    """Build a KWP2000 message with header and checksum.

    Format: [fmt] [target] [source] [data...] [checksum]
    fmt byte: 0x80 | length  (physical addressing, length in format byte)
    """
    length = len(data)
    if length > 63:
        # Use separate length byte (format 0xC0)
        header = bytes([0xC0, target, source, length])
    else:
        header = bytes([0x80 | length, target, source])

    msg = header + data
    checksum = sum(msg) & 0xFF
    return msg + bytes([checksum])


def _parse_response(raw: bytes) -> Optional[tuple[int, bytes]]:
    """Parse a KWP2000 response message.

    Returns:
        Tuple of (service_id, data_payload) or None if invalid.
    """
    if not raw or len(raw) < 3:
        return None

    has_address, data_len = header_layout(raw[0])
    data_start = 3 if has_address else 1    # fmt [target source] [length]
    if not data_len:
        if len(raw) <= data_start:
            return None
        data_len = raw[data_start]
        data_start += 1

    data_end = data_start + data_len
    if data_end + 1 > len(raw):  # +1 for checksum
        return None

    data = raw[data_start:data_end]
    if not data:
        return None

    return (data[0], data[1:])


class KWP2000:
    """KWP2000 diagnostic protocol over K-Line.

    Usage:
        kline = KLine("/dev/ttyS3")
        kline.open()
        kwp = KWP2000(kline)
        if kwp.start_session():
            data = kwp.read_local_id(0x01)  # read RPM
            kwp.stop_session()
    """

    def __init__(self, kline: KLine, ecu_address: int = ECU_ADDRESS) -> None:
        self.kline = kline
        self.ecu_address = ecu_address
        self._session_active = False
        self._last_exchange = 0.0       # monotonic time of the last bus traffic
        self.last_nrc: Optional[int] = None

    @property
    def session_active(self) -> bool:
        return self._session_active

    def _request_once(self, request: bytes) -> Optional[tuple[int, bytes]]:
        """One request on the bus and its final answer (None = silence)."""
        # Respect P3 timing (min time since the end of the last exchange)
        wait = self._last_exchange + P3_MIN - time.monotonic()
        if wait > 0:
            time.sleep(wait)

        self.kline.flush()      # leftovers of a broken frame, line noise
        self.kline.send(_build_message(self.ecu_address, TESTER_ADDRESS, request))
        deadline = time.monotonic() + P3_MAX
        timeout = 0.5
        while True:
            raw = self.kline.receive(timeout=timeout)
            self._last_exchange = time.monotonic()
            result = _parse_response(raw) if raw else None
            if (result and result[0] == 0x7F and result[1][1:2] == bytes([NRC_PENDING])
                    and self._last_exchange < deadline):
                timeout = P3_MAX
                continue
            return result

    def _send_request(self, service_id: int, data: bytes = b"") -> Optional[tuple[int, bytes]]:
        """Send a KWP2000 request and wait for response.

        Returns:
            Tuple of (response_sid, payload) or None on failure. After a
            failure ``last_nrc`` holds the ECU's refusal code, or None when
            the ECU did not answer at all.
        """
        self.last_nrc = None
        for _ in range(BUSY_RETRIES):
            result = self._request_once(bytes([service_id]) + data)
            if result is None:
                log.debug("No valid response for SID 0x%02X", service_id)
                return None

            resp_sid, payload = result
            if resp_sid == 0x7F:
                self.last_nrc = payload[1] if len(payload) >= 2 else 0x10
                if self.last_nrc == NRC_BUSY_REPEAT:
                    continue
                log.warning("Negative response: SID=0x%02X, NRC=0x%02X",
                            service_id, self.last_nrc)
                return None

            # Verify positive response
            expected = service_id + POSITIVE_RESPONSE_OFFSET
            if resp_sid != expected:
                log.warning("Unexpected response SID: 0x%02X (expected 0x%02X)",
                            resp_sid, expected)
                return None
            return (resp_sid, payload)
        return None

    def request(self, service_id: int, data: bytes = b"") -> Optional[tuple[int, bytes]]:
        """Send any single service; see :meth:`_send_request` for the result."""
        return self._send_request(service_id, data)

    def init_fast(self, wake_up: bool = False) -> bool:
        """Fast initialization (no 5-baud address): startCommunication.

        Args:
            wake_up: send the 25/25 ms wake-up pulse first. A real ECU needs
                it; the simulator's PTY has no line level to pull.
        """
        log.info("Attempting fast init...")
        if wake_up:
            self.kline.wake_up_pulse()
            self._last_exchange = 0.0   # the request must follow at once
        if self._send_request(SID_START_COMMUNICATION):
            log.info("Fast init successful")
            self._session_active = True
            return True

        log.info("Fast init failed, will need 5-baud init")
        return False

    def start_session(self, session_type: int = DIAG_SESSION_DEFAULT) -> bool:
        """Start a diagnostic session with the ECU.

        Args:
            session_type: Session type (0x81=default, 0x89=extended).

        Returns:
            True if session started successfully.
        """
        result = self._send_request(SID_START_DIAG_SESSION, bytes([session_type]))
        if result:
            log.info("Diagnostic session started (type=0x%02X)", session_type)
            self._session_active = True
            return True

        log.warning("Failed to start diagnostic session")
        return False

    def stop_session(self) -> bool:
        """Stop the current diagnostic session."""
        result = self._send_request(SID_STOP_DIAG_SESSION)
        self._session_active = False
        if result:
            log.info("Diagnostic session stopped")
            return True
        return False

    def tester_present(self) -> bool:
        """Send testerPresent keepalive to prevent session timeout.

        Should be called at least every 2 seconds during active session.
        A refusal also proves that the ECU is there and restarts its timer.
        """
        result = self._send_request(SID_TESTER_PRESENT)
        return result is not None or self.last_nrc is not None

    def read_ecu_id(self, option: int = 0x80) -> Optional[bytes]:
        """Read the ECU identification block (readEcuIdentification)."""
        result = self._send_request(SID_READ_ECU_ID, bytes([option]))
        return result[1][1:] if result else None

    def read_local_id(self, local_id: int) -> Optional[bytes]:
        """Read data by local identifier (readDataByLocalIdentifier).

        Args:
            local_id: Local identifier for the data to read.

        Returns:
            Raw data bytes (without SID and ID echo), or None on failure.
        """
        result = self._send_request(SID_READ_DATA_BY_LOCAL_ID, bytes([local_id]))
        if result:
            _, payload = result
            # Payload starts with the echoed local ID, then data
            if len(payload) > 1 and payload[0] == local_id:
                return payload[1:]
            return payload
        return None

    def read_dtcs(self) -> Optional[list[tuple[int, int]]]:
        """Read stored trouble codes (readDiagnosticTroubleCodesByStatus, 0x18).

        Request: 18 02 FF 00  (all identified DTCs, all groups)
        Response: 58 <count> (<dtc_hi> <dtc_lo> <status>)*count

        Returns:
            List of (raw_dtc_16bit, status_byte) tuples, or None on
            communication failure. An empty list means "no codes stored".
        """
        result = self._send_request(
            SID_READ_DTC_BY_STATUS,
            bytes([DTC_STATUS_ALL]) + DTC_GROUP_ALL.to_bytes(2, "big"))
        if result is None:
            return None
        _, payload = result
        if not payload:
            return []
        count = payload[0]
        data = payload[1:]
        dtcs: list[tuple[int, int]] = []
        for i in range(count):
            chunk = data[i * 3:i * 3 + 3]
            if len(chunk) < 3:
                break
            raw = (chunk[0] << 8) | chunk[1]
            if raw:
                dtcs.append((raw, chunk[2]))
        log.info("readDTC: %d code(s)", len(dtcs))
        return dtcs

    def clear_dtcs(self, group: int = DTC_GROUP_ALL) -> bool:
        """Clear stored trouble codes (clearDiagnosticInformation, 0x14).

        Args:
            group: DTC group to clear (default: all).

        Returns:
            True when the ECU confirmed the clear.
        """
        result = self._send_request(SID_CLEAR_DIAG_INFO,
                                    group.to_bytes(2, "big"))
        if result is None and group == DTC_GROUP_ALL and self.last_nrc is not None:
            # Refused, not silent: some ECUs know only their own group
            result = self._send_request(SID_CLEAR_DIAG_INFO,
                                        DTC_GROUP_POWERTRAIN.to_bytes(2, "big"))
        ok = result is not None
        log.info("clearDTC: %s", "OK" if ok else "FAILED")
        return ok

    def read_common_id(self, common_id: int) -> Optional[bytes]:
        """Read data by common identifier (readDataByCommonIdentifier).

        Args:
            common_id: Two-byte common identifier (e.g., 0xF190 for VIN).

        Returns:
            Raw data bytes, or None on failure.
        """
        id_bytes = common_id.to_bytes(2, "big")
        result = self._send_request(SID_READ_DATA_BY_COMMON_ID, id_bytes)
        if result:
            _, payload = result
            if len(payload) > 2:
                return payload[2:]  # skip echoed ID
            return payload
        return None
