from flask import Flask, send_from_directory, jsonify
from flask_cors import CORS
import subprocess
import os

app = Flask(__name__, static_folder='dashboard')
CORS(app) # Allow CORS for all routes

# Store the subprocess reference so we don't start it multiple times
ryu_process = None

@app.route('/')
def index():
    return send_from_directory(app.static_folder, 'index.html')

@app.route('/<path:path>')
def static_files(path):
    return send_from_directory(app.static_folder, path)

@app.route('/start-backend', methods=['POST'])
def start_backend():
    global ryu_process
    
    # Check if it's already running
    if ryu_process is not None and ryu_process.poll() is None:
        return jsonify({"status": "error", "message": "Backend is already running"}), 400

    try:
        # Start the ryu-manager in the background
        # We use Popen so it runs asynchronously without blocking the web server
        # Updated to use the module call directly as per user environment
        ryu_process = subprocess.Popen(
            ["python3", "-m", "ryu.cmd.manager", "ai_controller.py"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            cwd=os.path.dirname(os.path.abspath(__file__))
        )
        return jsonify({"status": "success", "message": "SDN Controller started successfully"}), 200
    except Exception as e:
        return jsonify({"status": "error", "message": str(e)}), 500

if __name__ == '__main__':
    print("Starting Launcher Server on http://localhost:5000")
    print("Remember: Mininet topology must still be started manually with 'sudo python3 mytopo_A_traffic.py'")
    app.run(host='0.0.0.0', port=5000)
