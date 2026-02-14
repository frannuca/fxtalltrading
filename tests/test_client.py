import sys
import types
import importlib

import pytest


@pytest.fixture()
def fake_quickfix_module(tmp_path, monkeypatch):
    """Install a lightweight fake quickfix module into sys.modules and import the client
    after installation. Yields a tuple (FXAllFIXClient, sent_messages) for tests to use.
    """
    fake_qf = types.SimpleNamespace()

    # Basic field classes
    class _Field:
        def __init__(self, value=None):
            self._value = value

        def getValue(self):
            return self._value

        def __str__(self):
            return str(self._value)

    class MsgType(_Field):
        pass

    class QuoteReqID(_Field):
        pass

    class Symbol(_Field):
        pass

    class ClOrdID(_Field):
        pass

    class HandlInst(_Field):
        pass

    class Side(_Field):
        pass

    class OrderID(_Field):
        pass

    class ExecType(_Field):
        pass

    class LastQty(_Field):
        pass

    class AvgPx(_Field):
        pass

    class OrdStatus(_Field):
        pass

    class TransactTime(_Field):
        def __init__(self):
            super().__init__(None)

    class OrdType(_Field):
        pass

    class OrderQty(_Field):
        pass

    class Price(_Field):
        pass

    # Header and Message
    class Header:
        def __init__(self):
            self._fields = {}

        def setField(self, field):
            # store by class name to keep simple
            self._fields[type(field).__name__] = field.getValue()

        def getField(self, field_obj):
            # set the incoming field_obj's _value based on stored header
            name = type(field_obj).__name__
            if name in self._fields:
                field_obj._value = self._fields[name]
            else:
                raise Exception(f"Header field {name} not present")

    class Group:
        def __init__(self, group_tag, delim_tag):
            self._fields = {}

        def setField(self, field):
            self._fields[type(field).__name__] = field.getValue()

    class Message:
        def __init__(self):
            self._header = Header()
            self._body = {}
            self._groups = []

        def getHeader(self):
            return self._header

        def setField(self, field):
            self._body[type(field).__name__] = field.getValue()

        def addGroup(self, group):
            self._groups.append(group)

    # Session and utilities
    sent_messages = []

    class Session:
        @staticmethod
        def sendToTarget(msg, sessionID):
            sent_messages.append((msg, sessionID))

    class SessionID:
        def __init__(self, s="FAKESESSION"):
            self.s = s

    class SessionSettings:
        def __init__(self, cfg):
            self.cfg = cfg

    class FileStoreFactory:
        def __init__(self, settings):
            self.settings = settings

    class FileLogFactory:
        def __init__(self, settings):
            self.settings = settings

    class SocketInitiator:
        def __init__(self, app, store_factory, settings, log_factory):
            self.app = app
            self.started = False

        def start(self):
            # simulate immediate logon callback
            self.started = True
            # call app.onLogon with a fake SessionID
            try:
                self.app.onLogon(SessionID("MOCKSESSION"))
            except Exception:
                pass

        def stop(self):
            self.started = False
            try:
                self.app.onLogout(SessionID("MOCKSESSION"))
            except Exception:
                pass

    # Attach to fake_qf namespace
    # Provide a minimal Application base so FXFixApp can subclass it
    fake_qf.Application = object
    fake_qf.MsgType = MsgType
    fake_qf.QuoteReqID = QuoteReqID
    fake_qf.Symbol = Symbol
    fake_qf.ClOrdID = ClOrdID
    fake_qf.HandlInst = HandlInst
    fake_qf.Side = Side
    fake_qf.OrderID = OrderID
    fake_qf.ExecType = ExecType
    fake_qf.LastQty = LastQty
    fake_qf.AvgPx = AvgPx
    fake_qf.OrdStatus = OrdStatus
    fake_qf.TransactTime = TransactTime
    fake_qf.OrdType = OrdType
    fake_qf.OrderQty = OrderQty
    fake_qf.Price = Price
    fake_qf.Message = Message
    fake_qf.Group = Group
    fake_qf.Session = Session
    fake_qf.SessionID = SessionID
    fake_qf.SessionSettings = SessionSettings
    fake_qf.FileStoreFactory = FileStoreFactory
    fake_qf.FileLogFactory = FileLogFactory
    fake_qf.SocketInitiator = SocketInitiator

    # Install into sys.modules so imports of 'quickfix' return our fake module
    module = types.ModuleType('quickfix')
    for name, val in fake_qf.__dict__.items():
        setattr(module, name, val)
    monkeypatch.setitem(sys.modules, 'quickfix', module)

    # Ensure fxall.client imports the fake quickfix; reload in case it was already imported
    import fxall.client as client_mod
    importlib.reload(client_mod)

    FXAllFIXClient = client_mod.FXAllFIXClient

    try:
        yield FXAllFIXClient, sent_messages
    finally:
        # cleanup: remove fake quickfix and reload client module to avoid leakage
        monkeypatch.delitem(sys.modules, 'quickfix', raising=False)
        importlib.reload(client_mod)


def test_start_and_logon(fake_quickfix_module):
    FXAllFIXClient, sent_messages = fake_quickfix_module
    client = FXAllFIXClient('some.cfg')
    client.start(wait_for_logon=1.0)
    # initiator created and started; no exception means logon simulated
    client.stop()


def test_request_quote_sends_message(fake_quickfix_module):
    FXAllFIXClient, sent_messages = fake_quickfix_module
    sent_messages.clear()
    client = FXAllFIXClient('some.cfg')
    client.start(wait_for_logon=1.0)

    qid = client.request_quote('EUR/USD', 1000000, 'BUY')
    assert qid is not None
    assert len(sent_messages) == 1
    msg, sess = sent_messages[0]
    # header should have MsgType R
    mt = module = sys.modules['quickfix'].MsgType()
    msg.getHeader().getField(mt)
    assert mt.getValue() == 'R'
    # body should contain QuoteReqID
    assert 'QuoteReqID' in msg._body

    client.stop()


def test_place_order_sends_new_order(fake_quickfix_module):
    FXAllFIXClient, sent_messages = fake_quickfix_module
    sent_messages.clear()
    client = FXAllFIXClient('some.cfg')
    client.start(wait_for_logon=1.0)

    clord = client.place_order('EUR/USD', 1000000, 'BUY', price=1.2345)
    assert clord is not None
    assert len(sent_messages) == 1
    msg, sess = sent_messages[0]
    mt = sys.modules['quickfix'].MsgType()
    msg.getHeader().getField(mt)
    assert mt.getValue() == 'D'
    assert 'ClOrdID' in msg._body
    assert 'Symbol' in msg._body
    assert 'OrderQty' in msg._body

    client.stop()


def test_incoming_quote_and_execution_report_parsing(fake_quickfix_module):
    FXAllFIXClient, sent_messages = fake_quickfix_module
    client = FXAllFIXClient('some.cfg')
    client.start(wait_for_logon=1.0)

    # Build and deliver a fake Quote (MsgType=S)
    qmsg = sys.modules['quickfix'].Message()
    qmsg.getHeader().setField(sys.modules['quickfix'].MsgType('S'))
    qmsg.setField(sys.modules['quickfix'].QuoteReqID('qreq-1'))
    qmsg.setField(sys.modules['quickfix'].Symbol('EUR/USD'))
    qmsg.setField(sys.modules['quickfix'].OrderQty(1000000))
    qmsg.setField(sys.modules['quickfix'].Price(1.2345))
    qmsg.setField(sys.modules['quickfix'].Side('BUY'))

    # Deliver to the app as if received from the counterparty
    client.app.fromApp(qmsg, client.app.session_id)
    assert client.app.wait_for_quote(timeout=1.0)
    assert client.app.last_quote_parsed is not None
    assert client.app.last_quote_parsed.symbol == 'EUR/USD'
    assert float(client.app.last_quote_parsed.price) == 1.2345

    # Build and deliver a fake ExecutionReport (MsgType=8)
    emsg = sys.modules['quickfix'].Message()
    emsg.getHeader().setField(sys.modules['quickfix'].MsgType('8'))
    emsg.setField(sys.modules['quickfix'].ClOrdID('cl-1'))
    emsg.setField(sys.modules['quickfix'].OrderID('ord-1'))
    emsg.setField(sys.modules['quickfix'].ExecType('0'))
    emsg.setField(sys.modules['quickfix'].OrdStatus('2'))
    emsg.setField(sys.modules['quickfix'].LastQty(1000000))
    emsg.setField(sys.modules['quickfix'].AvgPx(1.2345))
    emsg.setField(sys.modules['quickfix'].Symbol('EUR/USD'))

    client.app.fromApp(emsg, client.app.session_id)
    assert client.app.wait_for_execution_report(timeout=1.0)
    assert client.app.last_exec_parsed is not None
    assert client.app.last_exec_parsed.order_id == 'ord-1'

    client.stop()
