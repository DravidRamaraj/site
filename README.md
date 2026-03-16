# 🛰️ LTA Converter — Web Dashboard

A premium, interactive web application designed for the radio astronomy data processing pipeline. This tool provides a modern dashboard interface (with a "classic book" aesthetic) to manage, analyze, and convert GMRT `.lta` files using `ltahdr` and `xtract` on remote servers.

---

## ✨ Features

- **🚀 Remote processing**: Securely connect to servers (like `astro1`) via SSH.
- **📁 File Management**:
    - **Local Mode**: Upload `.lta` files from your machine.
    - **Remote Mode**: Browse the remote server's filesystem, including quick access to `/temp30/`.
- **📊 Smart metadata**: Automatically parses `ltahdr` output to extract scan numbers, antennas, and objects.
- **⚙️ Interactive Conversion**: A user-friendly form for `xtract` with:
    - Multi-scan selection support.
    - Format string presets (e.g., Amplitude/Phase, Real/Imag).
    - Real-time streaming logs from the server.
- **📥 SFTP download**: Direct download of converted `.txt` files to your local machine.

---

## 🛠️ Project Setup

### 1. Prerequisites
- **Python 3.9+** installed on your system.
- Access to a remote server with `xtract` installed in the PATH.

### 2. Installation

1.  **Clone or Copy the folder** to your target machine.
2.  **Navigate to the project directory**:
    ```powershell
    cd site
    ```
3.  **Create and Activate a Virtual Environment**:
    ```powershell
    # Windows
    python -m venv .venv
    .\.venv\Scripts\activate

    # Linux / macOS
    python -m venv .venv
    source .venv/bin/activate
    ```
4.  **Install dependencies**:
    ```powershell
    pip install -r requirements.txt
    ```

---

## 🚀 Running the Application

1.  **Start the Flask server**:
    ```powershell
    python app.py
    ```
2.  **Access the Dashboard**:
    Open your browser and navigate to:
    **[http://localhost:5000](http://localhost:5000)**

---

## 📖 Usage Guide

### Connecting
Enter your remote server hostname (e.g., `astro1`), username, and password. The system will establish a persistent SSH session.

### Browsing & Selecting
- **Remote Files**: Use the path input or the "Quick Access" buttons (`/temp30`, `Home`) to find your data.
- **Analysis**: Once selected, the system runs `ltahdr` automatically to provide stats about the scans and antennas in the file.

### Conversion
- Set your **Baselines** (e.g., `C00:C01` or `*:*` for all).
- Use the **Format Presets** dropdown to quickly choose standard GMRT output formats.
- Watch the **Live Logs**; if an error occurs on the server, you will see it in red immediately.

---

## 📦 Project Structure

- `app.py`: The Flask backend handling SSH, SFTP, and API logic.
- `static/`: Frontend assets (CSS and JavaScript).
- `templates/`: HTML interface.
- `requirements.txt`: Python package dependencies (`Flask`, `paramiko`, etc.).

---

## 👨‍💻 Developer Notes

- **Session Based**: SSH connections are tied to your browser session and are cleared when you disconnect.
- **Security**: Path inputs are sanitized to prevent directory traversal and shell injection.
- **Aesthetics**: The UI uses `Merriweather` typography and a parchment-inspired palette for a premium vintage look.
