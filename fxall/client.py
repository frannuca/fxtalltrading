# Replace REST/http client with QuickFIX-based implementation
"""FXAll FIX client using python-quickfix.

This module provides a minimal QuickFIX application and a convenience
FXAllFIXClient that can start a SocketInitiator and send QuoteRequest and
NewOrderSingle (order) messages. It is not a full production-ready client;
it demonstrates how to integrate QuickFIX with the project and includes
hooks where you can expand message handling and persistence.

Requirements:
- Install python-quickfix (the package name is typically `quickfix`)
- Provide a QuickFIX configuration file (see example below)

Example quickfix.cfg (very minimal):
[DEFAULT]
ConnectionType=initiator
HeartBtInt=30
FileStorePath=store
FileLogPath=log
StartTime=00:00:00
EndTime=00:00:00

[SESSION]
BeginString=FIX.4.4
SenderCompID=YOUR_SENDER
TargetCompID=YOUR_TARGET
SocketConnectHost=127.0.0.1
SocketConnectPort=9878

Usage:
    client = FXAllFIXClient("path/to/quickfix.cfg")
    client.start()  # starts initiator and waits for logon
    client.request_quote("EUR/USD", 1_000_000, "BUY")
    client.place_order("EUR/USD", 1_000_000, "BUY", price=1.2345)
    client.stop()
"""
from __future__ import annotations

import threading
import uuid
from typing import Optional
from pydantic import BaseModel, Field, ValidationError, field_validator

try:
    import quickfix as fix
except Exception as exc:  # pragma: no cover - informational when library missing
    fix = None


class FXAllFIXError(Exception):
    pass


class FXFixApp(fix.Application if fix is not None else object):
    """QuickFIX Application handling basic callbacks and storing session state.

    Stores the latest sessionID on logon and provides simple hooks for
    received messages. Users should override on_quote and on_execution_report
    to implement custom handling or synchronization.
    """

    def __init__(self):
        super().__init__()  # <-- IMPORTANT for SWIG director classes
        # store last session id and logon state
        self.session_id: Optional[fix.SessionID] = None
        self._logon_event = threading.Event()
        # storage and events for application-level messages so demos/tests can wait
        self.last_quote = None              # raw quickfix.Message for quote
        self.last_quote_parsed = None       # validated pydantic model for quote
        self.last_quote_parse_error = None
        self.last_exec_report = None       # raw quickfix.Message for exec report
        self.last_exec_parsed = None       # validated pydantic model for exec report
        self.last_exec_parse_error = None
        self._quote_event = threading.Event()
        self._exec_event = threading.Event()

    # QuickFIX callbacks
    def onCreate(self, sessionID):  # type: ignore[override]
        # called when session is created/configured
        # print or log if desired
        return

    def onLogon(self, sessionID):  # type: ignore[override]
        self.session_id = sessionID
        self._logon_event.set()

    def onLogout(self, sessionID):  # type: ignore[override]
        if self.session_id == sessionID:
            self._logon_event.clear()
            self.session_id = None

    def toAdmin(self, message, sessionID):  # type: ignore[override]
        return

    def fromAdmin(self, message, sessionID):  # type: ignore[override]
        return

    def toApp(self, message, sessionID):  # type: ignore[override]
        return

    def fromApp(self, message, sessionID):  # type: no cover - entrypoint for incoming app messages
        # called for application-level messages (quotes, exec reports, etc.)
        try:
            msg_type = fix.MsgType()
            message.getHeader().getField(msg_type)
            mt = msg_type.getValue()
        except Exception:
            # best-effort fallback
            mt = None

        # Basic dispatch - users can extend this block
        if mt == "S":  # Quote
            self.on_quote(message, sessionID)
            # store raw, try to parse/validate into pydantic model
            self.last_quote = message
            try:
                data = _parse_fix_message(message)
                parsed = QuoteMessage.model_validate(data)
                self.last_quote_parsed = parsed
                self.last_quote_parse_error = None
            except ValidationError as ve:
                self.last_quote_parsed = None
                self.last_quote_parse_error = ve
            except Exception as e:
                self.last_quote_parsed = None
                self.last_quote_parse_error = e
            finally:
                self._quote_event.set()
        elif mt == "8":  # ExecutionReport
            self.on_execution_report(message, sessionID)
            self.last_exec_report = message
            try:
                data = _parse_fix_message(message)
                parsed = ExecutionReportMessage.model_validate(data)
                self.last_exec_parsed = parsed
                self.last_exec_parse_error = None
            except ValidationError as ve:
                self.last_exec_parsed = None
                self.last_exec_parse_error = ve
            except Exception as e:
                self.last_exec_parsed = None
                self.last_exec_parse_error = e
            finally:
                self._exec_event.set()
        else:
            # unknown application message type - users can log or handle
            pass

    # Hook methods to be implemented/overridden by consumers
    def on_quote(self, message, sessionID):
        # called when a Quote (MsgType=S) is received
        # default: no-op
        return

    def on_execution_report(self, message, sessionID):
        # called when an ExecutionReport (MsgType=8) is received
        # default: no-op
        return

    # Helpers for waiting for logon
    def wait_for_logon(self, timeout: Optional[float] = None) -> bool:
        return self._logon_event.wait(timeout)

    # Helpers for waiting for application messages
    def wait_for_quote(self, timeout: Optional[float] = None) -> bool:
        """Wait until a Quote (MsgType=S) is received. Returns True on success."""
        return self._quote_event.wait(timeout)

    def wait_for_execution_report(self, timeout: Optional[float] = None) -> bool:
        """Wait until an ExecutionReport (MsgType=8) is received. Returns True on success."""
        return self._exec_event.wait(timeout)


class FXAllFIXClient:
    """Convenience client to start a QuickFIX initiator and send messages.

    The client expects a QuickFIX configuration file path. It uses FileStore
    and FileLog factories by default. This is intentionally minimal; for a
    production integration you'll want to configure secure logs/rotation and
    a resilient store.
    """

    def __init__(self, config_file: str):
        if fix is None:
            raise FXAllFIXError("python-quickfix is required; install the 'quickfix' package")

        self.config_file = config_file
        self.settings = fix.SessionSettings(config_file)
        self.app = FXFixApp()

        self.store_factory = fix.FileStoreFactory(self.settings)
        self.log_factory = fix.FileLogFactory(self.settings)
        self.initiator: Optional[fix.SocketInitiator] = None

        # a simple lock to prevent concurrent start/stop
        self._lock = threading.Lock()

    def start(self, wait_for_logon: float = 10.0):
        """Start the QuickFIX initiator and wait up to wait_for_logon seconds for logon.

        Raises FXAllFIXError on failure or timeout.
        """
        with self._lock:
            if self.initiator is not None:
                return

            try:

                self.comments = """Possible C/C++ prototypes are:
                                    FIX::SocketInitiator::SocketInitiator(FIX::Application &,FIX::MessageStoreFactory &,FIX::SessionSettings const &)
                                    FIX::SocketInitiator::SocketInitiator(FIX::Application &,FIX::MessageStoreFactory &,FIX::SessionSettings const &,FIX::LogFactory &)"""
                self.initiator = fix.SocketInitiator(self.app, self.store_factory, self.settings, self.log_factory)
                #self.initiator  = fix.ThreadedSocketInitiator(self.app, self.store_factory, self.settings, self.log_factory)
            except Exception as exc:
                raise FXAllFIXError(f"Failed to create initiator: {exc}") from exc

            try:
                self.initiator.start()
            except Exception as exc:
                raise FXAllFIXError(f"Failed to start initiator: {exc}") from exc

            ok = self.app.wait_for_logon(wait_for_logon)
            if not ok:
                # stop the initiator to clean up
                try:
                    self.initiator.stop()
                except Exception:
                    pass
                self.initiator = None
                raise FXAllFIXError("Timeout waiting for FIX logon")

    def stop(self):
        """Stop the initiator cleanly."""
        with self._lock:
            if self.initiator is None:
                return
            try:
                self.initiator.stop()
            finally:
                self.initiator = None

    def _get_session_id(self) -> fix.SessionID:
        if self.app.session_id is None:
            raise FXAllFIXError("No active FIX session. Ensure start() succeeded and session is logged on.")
        return self.app.session_id

    def request_quote(self, symbol: str, notional: float, side: str = "BUY") -> str:
        """Send a QuoteRequest (MsgType=R) for the given symbol and notional.

        Returns the generated QuoteReqID which can be correlated with an incoming
        Quote (MsgType=S) if the counterparty returns it.
        """
        qid = str(uuid.uuid4())

        # Build FIX QuoteRequest message
        msg = fix.Message()
        hdr = msg.getHeader()
        hdr.setField(fix.MsgType("R"))  # QuoteRequest

        # Required fields
        msg.setField(fix.QuoteReqID(qid))

        # NoRelatedSym group (146) with Symbol (55)
        group = fix.Group(146, 55)
        group.setField(fix.Symbol(symbol))
        # Optionally include side/order quantity if your counterpart expects them
        try:
            msg.addGroup(group)
        except Exception as exc:
            raise FXAllFIXError(f"Failed to build QuoteRequest group: {exc}") from exc

        # Send the message
        session_id = self._get_session_id()
        try:
            fix.Session.sendToTarget(msg, session_id)
        except Exception as exc:
            raise FXAllFIXError(f"Failed to send QuoteRequest: {exc}") from exc

        return qid

    def place_order(self, symbol: str, notional: float, side: str = "BUY", price: Optional[float] = None, order_type: str = "LIMIT") -> str:
        """Send a NewOrderSingle (MsgType=D) to place an order.

        Returns a generated ClOrdID for correlation with ExecutionReports.
        order_type: "LIMIT" or "MARKET" currently supported.
        """
        clord = str(uuid.uuid4())
        msg = fix.Message()
        hdr = msg.getHeader()
        hdr.setField(fix.MsgType("D"))  # NewOrderSingle

        # Standard required fields for NewOrderSingle
        msg.setField(fix.ClOrdID(clord))
        # HandlInst (21) = 1 (Automated execution order, private)
        msg.setField(fix.HandlInst('1'))
        # Side (54)
        side_val = '1' if side.upper() == 'BUY' else '2'
        msg.setField(fix.Side(side_val))
        # TransactTime (60)
        msg.setField(fix.TransactTime())
        # OrdType (40)
        ordtype_val = '1' if order_type.upper() == 'MARKET' else '2'  # 1=Market, 2=Limit
        msg.setField(fix.OrdType(ordtype_val))

        # Symbol and OrderQty (use 38 for notional)
        msg.setField(fix.Symbol(symbol))
        msg.setField(fix.OrderQty(float(notional)))

        if price is not None:
            msg.setField(fix.Price(float(price)))

        session_id = self._get_session_id()
        try:
            fix.Session.sendToTarget(msg, session_id)
        except Exception as exc:
            raise FXAllFIXError(f"Failed to send NewOrderSingle: {exc}") from exc

        return clord


# Pydantic models for parsed FIX messages

class QuoteMessage(BaseModel):
    quote_req_id: Optional[str] = Field(None, alias="QuoteReqID")
    quote_id: Optional[str] = Field(None, alias="QuoteID")
    symbol: str = Field(..., alias="Symbol")
    notional: Optional[float] = Field(None, alias="OrderQty")
    price: Optional[float] = Field(None, alias="Price")
    side: Optional[str] = Field(None, alias="Side")

    @field_validator("symbol")
    def symbol_must_be_ccy_pair(cls, v: str) -> str:
        if not isinstance(v, str) or "/" not in v:
            raise ValueError("symbol must be a currency pair like 'EUR/USD'")
        return v


class ExecutionReportMessage(BaseModel):
    cl_ord_id: Optional[str] = Field(None, alias="ClOrdID")
    order_id: Optional[str] = Field(None, alias="OrderID")
    exec_type: Optional[str] = Field(None, alias="ExecType")
    ord_status: Optional[str] = Field(None, alias="OrdStatus")
    filled_qty: Optional[float] = Field(None, alias="LastQty")
    avg_price: Optional[float] = Field(None, alias="AvgPx")
    symbol: Optional[str] = Field(None, alias="Symbol")
    side: Optional[str] = Field(None, alias="Side")

    @field_validator("filled_qty", "avg_price", mode="before")
    def coerce_numeric(cls, v):
        if v is None:
            return v
        try:
            return float(v)
        except Exception:
            raise ValueError("numeric fields must be coercible to float")


def _parse_fix_message(msg) -> dict:
    """Extracts a mapping of known field names to values from a quickfix.Message.

    Works with the test fake (msg._body dict) or real quickfix.Message (getHeader/getField/getField).
    Returns a dict suitable for pydantic model validation (keys like 'Symbol', 'Price', etc.).
    """
    fields = {}
    # If the test fake stores _body, prefer that (fast path)
    if hasattr(msg, "_body") and isinstance(msg._body, dict):
        fields.update(msg._body)

    # Best-effort extraction from real quickfix.Message
    try:
        if fix is not None and not fields:
            # list of field class names we want to extract
            wanted = ("QuoteReqID", "QuoteID", "ClOrdID", "OrderID", "LastQty", "AvgPx", "OrderQty", "Symbol", "Price", "Side", "ExecType", "OrdStatus")
            for fname in wanted:
                try:
                    field_cls = getattr(fix, fname)
                except Exception:
                    continue
                try:
                    f = field_cls()
                    # try header
                    try:
                        msg.getHeader().getField(f)
                        fields[fname] = f.getValue()
                        continue
                    except Exception:
                        pass
                    # try body
                    try:
                        msg.getField(f)
                        fields[fname] = f.getValue()
                    except Exception:
                        pass
                except Exception:
                    continue
    except Exception:
        # don't let parsing break the app
        pass

    return fields


__all__ = ["FXAllFIXClient", "FXAllFIXError"]
