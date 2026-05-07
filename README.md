# AI-Powered Software-Defined Networking (SDN) Controller

This repository contains an Intelligent SDN Controller that uses **Reinforcement Learning (Q-Learning)** to dynamically manage network traffic and mitigate congestion.

## 🌟 Overview
The project leverages the **Ryu SDN Framework** and **Mininet** to create a self-learning network environment. The controller monitors real-time bandwidth and automatically reroutes traffic between hosts when congestion is detected on the primary path.

## 🛠 Key Features
- **Dynamic Path Optimization**: Automatically switches between multiple network paths based on real-time traffic conditions.
- **Reinforcement Learning**: Implements a Q-Learning agent to learn the most efficient routing strategies.
- **Real-time Monitoring**: Periodically polls OpenFlow switches for port statistics to calculate throughput.
- **Custom Topology**: Includes a Mininet simulation with bandwidth-limited links to test congestion scenarios.

## 📁 Project Structure
- `ai_controller.py`: The core Ryu application with Q-learning logic.
- `mytopo_A_traffic.py`: Mininet topology script defining the network structure.
- `path_control.py`: Refined version of the path control logic with flow deletion capabilities.
- `path_control_qtable.py`: Specialized module for managing the Q-learning table.

## 🚀 Getting Started

### Prerequisites
- Python 3.x
- [Ryu SDN Framework](https://ryu-sdn.org/)
- [Mininet](http://mininet.org/)
- Open vSwitch

### Running the Project
1. **Start the Ryu Controller**:
   ```bash
   ryu-manager ai_controller.py
   ```
2. **Launch the Mininet Topology**:
   ```bash
   sudo python3 mytopo_A_traffic.py
   ```
3. **Generate Traffic**:
   Use the Mininet CLI to generate traffic between hosts:
   ```bash
   mininet> h1 iperf -s &
   mininet> h2 iperf -c 10.0.0.1 -t 100
   ```
4. **Observe Rerouting**:
   Check the controller logs to see the AI agent detecting congestion and installing new flows to reroute traffic.

## 🧠 How it Works
- **State**: `NORMAL` (High Bandwidth) or `CONGESTED` (Low Bandwidth).
- **Actions**: `PATH_A` (Direct) or `PATH_B` (Alternative).
- **Reward**: Positive reward for maintaining bandwidth above the threshold; negative reward otherwise.

---
Developed as an experimental project for AI-driven Network Management.
