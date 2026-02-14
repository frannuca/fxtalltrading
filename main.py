import os
import time
from fxall.client import FXAllFIXClient, FXAllFIXError


def _extract_fix_fields(msg):
    """Best-effort extraction of well-known FIX fields from a quickfix.Message.
    Returns a dict of found field names to values. Works with the fake quickfix used
    in tests (which stores fields in msg._body) and with real quickfix if available.
    """
    fields = {}
    try:
        import quickfix as fix
    except Exception:
        fix = None

    # First, try to use the test fake representation
    if hasattr(msg, "_body"):
        # fake module stores body as a dict of field class names
        fields.update(msg._body)
    else:
        # Best-effort with real quickfix: try well-known field types
        if fix is not None:
            for fname in ("QuoteReqID", "QuoteID", "ClOrdID", "OrderQty", "Symbol", "Price", "Side", "ExecType", "OrdStatus"):
                try:
                    field_cls = getattr(fix, fname)
                    field = field_cls()
                    # try header first
                    try:
                        msg.getHeader().getField(field)
                        fields[fname] = field.getValue()
                        continue
                    except Exception:
                        pass
                    # then body
                    try:
                        msg.getField(field)
                        fields[fname] = field.getValue()
                    except Exception:
                        pass
                except Exception:
                    continue
    return fields


def main():
    print("Hello from fxalltrading!")

    os.environ["FXALL_DEMO"] = "1"  # set this to "1" to enable the FIX demo (requires FXALL_FIX_CFG env var)
    os.environ["FXALL_FIX_CFG"] = "/Users/fran/code/python/fxalltrading/quickfix.cfg.sample"  # path to a QuickFIX config file for the demo (adjust as needed)
    # Demo mode - only run FIX demo if FXALL_DEMO=1
    if os.environ.get("FXALL_DEMO") != "1":
        print("Set FXALL_DEMO=1 and provide FXALL_FIX_CFG to run a FIX demo.")
        return

    cfg = os.environ.get("FXALL_FIX_CFG")
    if not cfg:
        print("FXALL_FIX_CFG must point to a QuickFIX config file to run demo.")
        return

    client = FXAllFIXClient(cfg)
    try:
        # start and wait for logon
        print("Starting FIX initiator and waiting for logon...")
        client.start(wait_for_logon=10.0)
        print("Logged on. Sending demo requests...")

        # Request a quote (note: behavior depends on counterparty)
        qid = client.request_quote("EUR/USD", 1_000_000, "BUY")
        print("Sent QuoteRequest, QuoteReqID=", qid)

        # Wait briefly for an incoming Quote (MsgType=S) and print fields
        if client.app.wait_for_quote(timeout=5.0):
            print("Received Quote message:")
            try:
                fields = _extract_fix_fields(client.app.last_quote)
                print(fields)
            except Exception as e:
                print("(failed to extract fields)", e)
        else:
            print("No Quote received within timeout")

        # Place a limit order referencing the quoted price if available.
        # For demo we use a sample price; in a real integration use the quote returned by the counterparty.
        clord = client.place_order("EUR/USD", 1_000_000, "BUY", price=1.2345)
        print("Sent NewOrderSingle, ClOrdID=", clord)

        # Wait for an ExecutionReport (MsgType=8) and print fields
        if client.app.wait_for_execution_report(timeout=5.0):
            print("Received ExecutionReport message:")
            try:
                fields = _extract_fix_fields(client.app.last_exec_report)
                print(fields)
            except Exception as e:
                print("(failed to extract fields)", e)
        else:
            print("No ExecutionReport received within timeout")

        # allow some time for messages to be exchanged in the demo
        time.sleep(1.0)

    except FXAllFIXError as e:
        print("FIX error:", e)
    except Exception as e:  # pragma: no cover - defensive
        print("Unexpected error:", e)
    finally:
        try:
            client.stop()
        except Exception:
            pass


if __name__ == "__main__":
    main()
