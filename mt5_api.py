import MetaTrader5 as mt5
import pandas as pd
from datetime import datetime, timedelta, timezone
from flask import Flask, request, jsonify
from waitress import serve
from dotenv import load_dotenv
import os

load_dotenv()

REQUIRED_ENV_VARS = ["MT5_LOGIN", "MT5_PASSWORD", "MT5_SERVER", "MT5_PATH"]

missing = [var for var in REQUIRED_ENV_VARS if not os.getenv(var)]

if missing:
    print("\n❌ ERROR: Missing required environment variables!")
    print("Please set the following in your .env file:\n")
    for var in missing:
        print(f"  - {var}")
    print("\nExample .env format:\n")
    print("MT5_LOGIN=12345678")
    print("MT5_PASSWORD=yourpassword")
    print("MT5_SERVER=MetaQuotes-Demo")
    print("MT5_PATH=C:\\Program Files\\MetaTrader 5\\terminal64.exe\n")
    exit(1)

app = Flask(__name__)

MT5_LOGIN = int(os.getenv("MT5_LOGIN"))
MT5_PASSWORD = os.getenv("MT5_PASSWORD")
MT5_SERVER = os.getenv("MT5_SERVER")
MT5_PATH = os.getenv("MT5_PATH")

MT5_CONNECTED = os.getenv("MT5_CONNECTED")

def initialize_mt5_connection():
    global MT5_CONNECTED
    if not mt5.initialize(path=MT5_PATH, login=MT5_LOGIN, password=MT5_PASSWORD, server=MT5_SERVER):
        print(f"MetaTrader 5 initialization failed, error code: {mt5.last_error()}")
        MT5_CONNECTED = False
        return False
    else:
        print("MetaTrader 5 initialized successfully.")
        print(mt5.terminal_info())
        print(mt5.account_info())
        MT5_CONNECTED = True
        return True

with app.app_context():
    if not initialize_mt5_connection():
        print("Fatal: Could not connect to MT5. Exiting.")
        pass

@app.route('/health', methods=['GET'])
def health_check():
    return jsonify({"status": "ok", "mt5_connected": MT5_CONNECTED})

@app.route('/account_info', methods=['GET'])
def get_account_info():
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500
    account_info = mt5.account_info()
    if account_info:
        return jsonify(account_info._asdict())
    return jsonify({"error": f"Failed to get account info: {mt5.last_error()}"}), 500

@app.route('/symbol_info/<string:symbol>', methods=['GET'])
def get_symbol_info(symbol):
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500
    if not mt5.symbol_select(symbol, True):
        return jsonify({"error": f"Failed to select symbol {symbol}: {mt5.last_error()}"}), 404

    symbol_info = mt5.symbol_info_tick(symbol)
    if symbol_info:
        return jsonify({
            "symbol": symbol,
            "bid": symbol_info.bid,
            "ask": symbol_info.ask,
            "last": symbol_info.last,
            "volume": symbol_info.volume,
            "time": datetime.fromtimestamp(symbol_info.time).isoformat()
        })
    return jsonify({"error": f"Could not get tick data for {symbol}: {mt5.last_error()}"}), 500

@app.route('/history_trades', methods=['GET'])
def get_trade_history():
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500

    utc_to = datetime.now(timezone.utc)
    utc_from = utc_to - timedelta(days=30)

    history_deals = mt5.history_deals_get(utc_from, utc_to)
    if history_deals is not None:
        deals_list = [deal._asdict() for deal in history_deals]
        for deal in deals_list:
            if 'time' in deal:
                deal['time'] = datetime.fromtimestamp(deal['time']).isoformat()
            if 'time_msc' in deal:
                deal['time_msc'] = datetime.fromtimestamp(deal['time_msc'] / 1000).isoformat()

        return jsonify(deals_list)
    return jsonify({"error": f"Failed to get trade history: {mt5.last_error()}"}), 500

@app.route('/positions', methods=['GET'])
def get_open_positions():
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500

    positions = mt5.positions_get()
    if positions is not None:
        positions_list = []
        for pos in positions:
            pos_dict = pos._asdict()
            pos_dict['time'] = datetime.fromtimestamp(pos_dict['time']).isoformat()
            positions_list.append(pos_dict)
        return jsonify(positions_list)
    return jsonify({"error": f"Failed to get open positions: {mt5.last_error()}"}), 500


@app.route('/trade', methods=['POST'])
def execute_trade():
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500

    data = request.get_json()
    symbol = data.get('symbol')
    volume = data.get('volume')
    trade_type = data.get('type')
    deviation = data.get('deviation', 10)
    price = data.get('price')

    if not all([symbol, volume, trade_type]):
        return jsonify({"error": "Missing required trade parameters (symbol, volume, type)"}), 400

    if not mt5.symbol_select(symbol, True):
        return jsonify({"error": f"Failed to select symbol {symbol} for trade: {mt5.last_error()}"}), 404

    point = mt5.symbol_info(symbol).point
    if trade_type.upper() == "BUY":
        order_type = mt5.ORDER_TYPE_BUY
        order_price = mt5.symbol_info_tick(symbol).ask if price is None else price
    elif trade_type.upper() == "SELL":
        order_type = mt5.ORDER_TYPE_SELL
        order_price = mt5.symbol_info_tick(symbol).bid if price is None else price
    else:
        return jsonify({"error": "Invalid trade type. Must be 'BUY' or 'SELL'"}), 400

    request_body = {
        "action": mt5.TRADE_ACTION_DEAL,
        "symbol": symbol,
        "volume": float(volume),
        "type": order_type,
        "price": order_price,
        "deviation": deviation,
        "magic": 234567,
        "comment": f"NodeJS {trade_type.lower()} order",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request_body)
    print("MT5 DATA :::: \n",result)
    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return jsonify({
            "status": "success",
            "message": "Order executed successfully",
            "ticket": result.order,
            "deal": result.deal,
            "price": result.price,
            "volume": result.volume,
            "comment": result.comment,
            "retcode": result.retcode,
            "request_id": result.request_id,
            "retcode_external": result.retcode_external
        })
    else:
        return jsonify({
            "status": "failed",
            "error": f"Order failed, retcode={result.retcode}, comment={result.comment}",
            "mt5_error_id": mt5.last_error(),
            "request_result": result._asdict()
        }), 500

@app.route('/close_position', methods=['POST'])
def close_position_api():
    if not MT5_CONNECTED:
        return jsonify({"error": "MT5 not connected"}), 500

    data = request.get_json()
    position_ticket = data.get('ticket')
    symbol = data.get('symbol')
    volume = data.get('volume')

    if not all([position_ticket, symbol, volume]):
        return jsonify({"error": "Missing required parameters (ticket, symbol, volume)"}), 400

    positions = mt5.positions_get(ticket=position_ticket)
    if not positions:
        return jsonify({"error": f"Position with ticket {position_ticket} not found."}), 404

    position_to_close = positions[0]
    
    if position_to_close.type == mt5.POSITION_TYPE_BUY:
        order_type = mt5.ORDER_TYPE_SELL
        close_price = mt5.symbol_info_tick(symbol).bid
    else:
        order_type = mt5.ORDER_TYPE_BUY
        close_price = mt5.symbol_info_tick(symbol).ask

    request_body = {
        "action": mt5.TRADE_ACTION_DEAL,
        "position": position_ticket,
        "symbol": symbol,
        "volume": float(volume),
        "type": order_type,
        "price": close_price,
        "deviation": 100,
        "magic": 234567,
        "comment": "python script close via API",
        "type_time": mt5.ORDER_TIME_GTC,
        "type_filling": mt5.ORDER_FILLING_IOC,
    }

    result = mt5.order_send(request_body)
    if result.retcode == mt5.TRADE_RETCODE_DONE:
        return jsonify({
            "status": "success",
            "message": f"Position {position_ticket} closed successfully",
            "ticket": result.order,
            "deal": result.deal,
            "retcode": result.retcode
        })
    else:
        return jsonify({
            "status": "failed",
            "error": f"Failed to close position {position_ticket}, retcode={result.retcode}, comment={result.comment}",
            "mt5_error_id": mt5.last_error(),
            "request_result": result._asdict()
        }), 500

if __name__ == '__main__':
    serve(app,host='127.0.0.1', port=5000)
    mt5.shutdown()
    print("MetaTrader 5 connection shutdown.")