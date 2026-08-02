# 📚 Distributed Library Management System

A distributed library management system built as a college practical for Distributed Computing at NMIMS. Demonstrates core distributed systems concepts including replication, RPC, fault tolerance, caching, and load balancing — all running on a single machine without Docker.

---

## ⚙️ Distributed Concepts Implemented

| Concept | Implementation |
|---------|---------------|
| 🔁 Replication | MySQL Master-Slave (ports 3306 → 3307) |
| 🔗 RPC Communication | Python built-in `xmlrpc` library — no REST APIs |
| ⚡ Fault Tolerance | 3-state Circuit Breaker (CLOSED → OPEN → HALF-OPEN) |
| 💓 Heartbeat Monitoring | Pings all services every 10s, logs status changes |
| 🔒 DB Locking | `SELECT ... FOR UPDATE` prevents race conditions |
| 📩 Notification Queue | Alerts waiting users when reserved books are returned |
| ⚡ Caching | TTL dictionary cache (60s) with visible hit/miss tracking |
| ⚖️ Load Balancing | Round-robin across 2 BookService instances |
| 🧵 Concurrency | `ThreadingMixIn` on every XML-RPC server |

---

## 🏗️ System Architecture

```
Browser (index.html)
        ↓
Gateway :9000  ←  HTTP/JSON bridge
        ↓
LoadBalancer :8000  ←  round-robin + circuit breaker
      ↙         ↘
BookService    BookService
  :8001          :8002
        ↓
  MySQL Slave :3307  ←── replicates ──  MySQL Master :3306
                                                ↑
                                    UserService :8003
                                    BorrowService :8004
                                    NotificationService :8005
                                    HeartbeatMonitor :8006
```

---

## 🗂️ Project Structure

```
LMS/
├── config.py                  # DB config from .env
├── book_service.py            # Book CRUD + TTL cache       (ports 8001, 8002)
├── user_service.py            # Auth + user management      (port 8003)
├── borrow_service.py          # Borrow/return/reserve       (port 8004)
├── notification_service.py    # Availability notifications  (port 8005)
├── heartbeat_monitor.py       # Service health monitoring   (port 8006)
├── load_balancer.py           # Round-robin + circuit breaker (port 8000)
├── gateway.py                 # HTTP ↔ XML-RPC bridge       (port 9000)
├── index.html                 # Frontend — User + Admin dashboards
├── schema.sql                 # MySQL schema + seed data
├── start_all.py               # Launches all services at once
├── .env.example               # Environment variable template
└── README.md
```

---

## 🌐 Service Ports

| Service | Port |
|---------|------|
| Gateway (HTTP entry point for frontend) | 9000 |
| LoadBalancer | 8000 |
| BookService Instance 1 | 8001 |
| BookService Instance 2 | 8002 |
| UserService | 8003 |
| BorrowService | 8004 |
| NotificationService | 8005 |
| HeartbeatMonitor | 8006 |
| MySQL Master | 3306 |
| MySQL Slave | 3307 |

---

## 🚀 Setup & Running

### Prerequisites
- Python 3.11+
- MySQL 8.0 with a second instance configured on port 3307
- pip packages: `mysql-connector-python` `python-dotenv`

### 1. Install dependencies
```bash
pip install mysql-connector-python python-dotenv
```

### 2. Configure environment
```bash
cp .env.example .env
# Fill in your MySQL credentials in .env
```

### 3. Set up the database
Run `schema.sql` on your MySQL Master (port 3306) via Workbench or CLI:
```bash
mysql -u root -p < schema.sql
```

### 4. Configure MySQL replication
- Enable binary logging on Master in `my.ini`
- Initialize and run a second MySQL instance on port 3307
- Configure slave to replicate `library_db` from master

### 5. Start all services
```bash
python start_all.py
```
This opens a separate terminal window for each service.

### 6. Open the frontend
Open `index.html` directly in your browser.

---

## 👤 Demo Credentials

| Username | Password | Role |
|----------|----------|------|
| admin | admin123 | Admin |
| alice | user123 | User |
| bob | user123 | User |
| charlie | user123 | User |

> ⚠️ Demo-only credentials for local development. Do not use in production.

---

## 👥 User Dashboard Features
- Browse and search books with real-time results
- Cache hit/miss indicator on every search (⚡ vs 🗄️)
- Borrow and return books
- Reserve unavailable books
- View personal borrow history and reservations

## 🛠️ Admin Dashboard Features
- Add, edit, and delete books
- Manage users — activate, deactivate, delete
- View all borrow records and reservations
- Monitor live service health and heartbeat status
- View circuit breaker state per BookService instance
- Filter system logs by service and log level

---

## ⚠️ Disclaimer
Built for educational purposes as part of a Distributed Computing practical at NMIMS. Not intended for production deployment.
