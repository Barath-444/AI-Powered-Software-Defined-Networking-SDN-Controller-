const API_URL = 'http://localhost:8080/api/stats';

// DOM Elements
const valState = document.getElementById('val-state');
const valBw = document.getElementById('val-bw');
const valAction = document.getElementById('val-action');
const valReward = document.getElementById('val-reward');
const qTableBody = document.getElementById('q-table-body');
const statusCircle = document.querySelector('.status-circle');
const statusText = document.querySelector('.status-text');
const btnStartBackend = document.getElementById('btn-start-backend');

// Chart Setup
const ctx = document.getElementById('bwChart').getContext('2d');
Chart.defaults.color = '#94a3b8';
Chart.defaults.font.family = "'Inter', sans-serif";

const bwChart = new Chart(ctx, {
    type: 'line',
    data: {
        labels: [], // Time labels
        datasets: [{
            label: 'Throughput (Mbps)',
            data: [],
            borderColor: '#3b82f6',
            backgroundColor: 'rgba(59, 130, 246, 0.1)',
            borderWidth: 2,
            pointBackgroundColor: '#3b82f6',
            pointBorderColor: '#1e293b',
            pointRadius: 4,
            pointHoverRadius: 6,
            fill: true,
            tension: 0.4
        }]
    },
    options: {
        responsive: true,
        maintainAspectRatio: false,
        scales: {
            y: {
                beginAtZero: true,
                grid: {
                    color: 'rgba(255, 255, 255, 0.05)',
                }
            },
            x: {
                grid: {
                    display: false
                }
            }
        },
        plugins: {
            legend: {
                display: false
            }
        },
        animation: {
            duration: 0
        }
    }
});

const maxDataPoints = 20;

async function fetchStats() {
    try {
        const response = await fetch(API_URL);
        if (!response.ok) throw new Error('Network response was not ok');
        const data = await response.json();
        
        updateDashboard(data);
        setConnectionStatus(true);
    } catch (error) {
        console.error('Error fetching stats:', error);
        setConnectionStatus(false);
    }
}

function updateDashboard(data) {
    // Update simple values
    valBw.textContent = data.bw_mbps.toFixed(2);
    
    valState.textContent = data.state;
    if (data.state === 'NORMAL') {
        valState.className = 'value state-normal';
    } else if (data.state === 'CONGESTED') {
        valState.className = 'value state-congested';
    } else {
        valState.className = 'value';
    }

    valAction.textContent = data.action === 'UNKNOWN' ? '--' : data.action;
    
    valReward.textContent = data.reward;
    if (data.reward > 0) {
        valReward.className = 'value val-positive';
    } else if (data.reward < 0) {
        valReward.className = 'value val-negative';
    } else {
        valReward.className = 'value';
    }

    // Update Chart
    const now = new Date();
    const timeLabel = `${now.getHours().toString().padStart(2, '0')}:${now.getMinutes().toString().padStart(2, '0')}:${now.getSeconds().toString().padStart(2, '0')}`;
    
    bwChart.data.labels.push(timeLabel);
    bwChart.data.datasets[0].data.push(data.bw_mbps);

    if (bwChart.data.labels.length > maxDataPoints) {
        bwChart.data.labels.shift();
        bwChart.data.datasets[0].data.shift();
    }
    bwChart.update();

    // Update Q-Table
    updateQTable(data.q_table);
}

function updateQTable(qTable) {
    qTableBody.innerHTML = '';
    
    if (Object.keys(qTable).length === 0) {
        qTableBody.innerHTML = '<tr><td colspan="3" style="text-align: center; color: var(--text-muted)">Agent learning...</td></tr>';
        return;
    }

    for (const [state, actions] of Object.entries(qTable)) {
        const tr = document.createElement('tr');
        
        const tdState = document.createElement('td');
        tdState.textContent = state;
        tr.appendChild(tdState);

        const tdPathA = document.createElement('td');
        const qA = actions['PATH_A'] || 0;
        tdPathA.textContent = qA.toFixed(4);
        tdPathA.className = qA > 0 ? 'val-positive' : (qA < 0 ? 'val-negative' : '');
        tr.appendChild(tdPathA);

        const tdPathB = document.createElement('td');
        const qB = actions['PATH_B'] || 0;
        tdPathB.textContent = qB.toFixed(4);
        tdPathB.className = qB > 0 ? 'val-positive' : (qB < 0 ? 'val-negative' : '');
        tr.appendChild(tdPathB);

        qTableBody.appendChild(tr);
    }
}

function setConnectionStatus(isConnected) {
    if (isConnected) {
        statusText.textContent = 'Connected';
        statusCircle.className = 'status-circle green';
    } else {
        statusText.textContent = 'Disconnected';
        statusCircle.className = 'status-circle red';
    }
}

// Start Backend Logic
btnStartBackend.addEventListener('click', async () => {
    try {
        btnStartBackend.disabled = true;
        btnStartBackend.textContent = 'Starting...';
        
        const response = await fetch('http://localhost:5000/start-backend', {
            method: 'POST'
        });
        
        const data = await response.json();
        
        if (response.ok) {
            btnStartBackend.textContent = 'Running';
            btnStartBackend.classList.add('running');
        } else {
            alert('Error: ' + data.message);
            btnStartBackend.disabled = false;
            btnStartBackend.textContent = 'Start Backend';
        }
    } catch (error) {
        console.error('Error starting backend:', error);
        alert('Could not connect to Launcher. Make sure launcher.py is running on port 5000.');
        btnStartBackend.disabled = false;
        btnStartBackend.textContent = 'Start Backend';
    }
});

// Initial fetch and polling
fetchStats();
setInterval(fetchStats, 2000); // Poll every 2 seconds
