"""A pretend Pi for the position check: python fake_pi_positions.py <port> <cart> <answers json>.
GET /api/status, /api/commands (static/catalogs.json for the cart), /api/log; POST /api/command answers
from the given {command: line}, anything else "OK". No Arduino, nothing moves."""
import json
import sys

from flask import Flask, jsonify, request

port, cart, answers = int(sys.argv[1]), sys.argv[2], json.loads(sys.argv[3])
catalogs = json.load(open('d:/frank/Logitech Intern/pc-led-controller/static/catalogs.json', encoding='utf-8'))
app = Flask(__name__)
sent = []


@app.get('/api/status')
def status():
    return jsonify(arduino_status='connected', cart=cart, arduino_session='fake-1', command_timeout=30,
                   max_command_timeout=130, app_version='fake')


@app.get('/api/commands')
def commands():
    return jsonify(catalogs[cart])


@app.get('/api/log')
def log():
    return jsonify(log=[], running=None)


@app.post('/api/command')
def command():
    cmd = request.get_json()['command']
    sent.append(cmd)
    line = answers.get(cmd)
    return jsonify(arduino_result='OK', arduino_response=([line] if line else []) + ['OK'], arduino_session='fake-1')


@app.get('/sent')
def sent_list():
    return jsonify(sent)


app.run(port=port)
