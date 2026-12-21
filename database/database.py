import sqlite3
import os

# Database file path (default to local)
DB_PATH = os.getenv("DATABASE_PATH", "zed_sni.db")

def init_db():
    """Initializes the SQLite database and creates tables if they don't exist."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()

    # Table for real-time test results
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS test_results (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        hostname TEXT NOT NULL,
        network TEXT,
        status TEXT NOT NULL,
        dns INTEGER,
        tcp INTEGER,
        tls INTEGER,
        https INTEGER,
        latency_ms INTEGER,
        timestamp DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # Table for monitored hosts
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS monitored_hosts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        hostname TEXT NOT NULL UNIQUE,
        network TEXT,
        enabled INTEGER DEFAULT 1,
        last_status TEXT,
        last_latency_ms INTEGER,
        last_checked_at DATETIME,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP
    )
    """)

    # --- NEW: Table for Community Verified Hosts ---
    cursor.execute("""
    CREATE TABLE IF NOT EXISTS community_hosts (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        hostname TEXT NOT NULL,
        network TEXT NOT NULL,
        shared_by_user_id INTEGER,
        created_at DATETIME DEFAULT CURRENT_TIMESTAMP,
        UNIQUE(hostname, network)
    )
    """)

    conn.commit()
    conn.close()

def save_result(hostname, status, dns, tcp, tls, https, latency_ms, network="Global"):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    INSERT INTO test_results (hostname, network, status, dns, tcp, tls, https, latency_ms)
    VALUES (?, ?, ?, ?, ?, ?, ?, ?)
    """, (hostname, network, status, 1 if dns else 0, 1 if tcp else 0, 1 if tls else 0, 1 if https else 0, latency_ms))
    conn.commit()
    conn.close()

def get_recent_results(hostname, limit=10):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
    SELECT status, latency_ms, timestamp FROM test_results
    WHERE hostname = ? ORDER BY timestamp DESC LIMIT ?
    """, (hostname, limit))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def get_hostname_stats(hostname):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT COUNT(*) as total FROM test_results WHERE hostname = ?", (hostname,))
    total_tests = cursor.fetchone()["total"]
    
    if total_tests == 0:
        conn.close()
        return None

    cursor.execute("SELECT COUNT(*) as active FROM test_results WHERE hostname = ? AND status = 'ACTIVE'", (hostname,))
    active_tests = cursor.fetchone()["active"]

    cursor.execute("SELECT AVG(latency_ms) as avg_latency FROM test_results WHERE hostname = ? AND latency_ms IS NOT NULL", (hostname,))
    avg_latency = cursor.fetchone()["avg_latency"]
    cursor.execute("SELECT MIN(latency_ms) as best_latency FROM test_results WHERE hostname = ? AND latency_ms IS NOT NULL", (hostname,))
    best_latency = cursor.fetchone()["best_latency"]
    cursor.execute("SELECT MAX(latency_ms) as worst_latency FROM test_results WHERE hostname = ? AND latency_ms IS NOT NULL", (hostname,))
    worst_latency = cursor.fetchone()["worst_latency"]

    cursor.execute("SELECT timestamp FROM test_results WHERE hostname = ? ORDER BY timestamp DESC LIMIT 1", (hostname,))
    last_check_row = cursor.fetchone()
    last_check = last_check_row["timestamp"] if last_check_row else None

    conn.close()
    return {
        "hostname": hostname,
        "total_tests": total_tests,
        "active_tests": active_tests,
        "uptime_percent": round((active_tests / total_tests) * 100, 2),
        "avg_latency": round(avg_latency, 2) if avg_latency else None,
        "best_latency": round(best_latency, 2) if best_latency else None,
        "worst_latency": round(worst_latency, 2) if worst_latency else None,
        "last_check": last_check
    }

def get_top_hostnames(limit=5):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
    SELECT 
        hostname,
        COUNT(*) as total_tests,
        AVG(CASE WHEN status = 'ACTIVE' THEN 1 ELSE 0 END) * 100 as success_rate,
        AVG(latency_ms) as average_latency
    FROM test_results
    GROUP BY hostname
    ORDER BY total_tests DESC
    LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

def add_monitored_host(hostname, network="Global"):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("""
        INSERT INTO monitored_hosts (hostname, network)
        VALUES (?, ?)
        """, (hostname, network))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False
    finally:
        conn.close()

def remove_monitored_host(hostname):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("DELETE FROM monitored_hosts WHERE hostname = ?", (hostname,))
    conn.commit()
    conn.close()

def get_monitored_hosts():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
    SELECT id, hostname, network, enabled, last_status, last_latency_ms, last_checked_at
    FROM monitored_hosts
    ORDER BY created_at DESC
    """)
    rows = cursor.fetchall()
    conn.close()
    return [tuple(row) for row in rows]

def update_monitored_host(hostname, status, latency_ms):
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    cursor.execute("""
    UPDATE monitored_hosts 
    SET last_status = ?, last_latency_ms = ?, last_checked_at = CURRENT_TIMESTAMP
    WHERE hostname = ?
    """, (status, latency_ms, hostname))
    conn.commit()
    conn.close()

def get_monitored_host(hostname):
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("SELECT * FROM monitored_hosts WHERE hostname = ?", (hostname,))
    row = cursor.fetchone()
    conn.close()
    return dict(row) if row else None

# --- NEW: Community Host Functions ---

def share_community_host(hostname, network, user_id):
    """Adds a verified host to the community database."""
    conn = sqlite3.connect(DB_PATH)
    cursor = conn.cursor()
    try:
        cursor.execute("""
        INSERT INTO community_hosts (hostname, network, shared_by_user_id)
        VALUES (?, ?, ?)
        """, (hostname, network, user_id))
        conn.commit()
        return True
    except sqlite3.IntegrityError:
        return False  # Already shared
    finally:
        conn.close()

def get_top_community_hosts(limit=5):
    """Retrieves the most frequently shared community hostnames."""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    cursor = conn.cursor()
    cursor.execute("""
    SELECT 
        hostname,
        network,
        COUNT(*) as share_count,
        MAX(created_at) as last_shared_at
    FROM community_hosts
    GROUP BY hostname, network
    ORDER BY share_count DESC
    LIMIT ?
    """, (limit,))
    rows = cursor.fetchall()
    conn.close()
    return [dict(row) for row in rows]

# --- Account pool ---
def _pool_init(conn):
    conn.execute("CREATE TABLE IF NOT EXISTS account_pool (id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT, country TEXT, details TEXT, used INTEGER DEFAULT 0, created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP)")
def add_pool(kind,country,details):
    conn=sqlite3.connect(DB_PATH); _pool_init(conn)
    conn.execute("INSERT INTO account_pool(kind,country,details) VALUES(?,?,?)",(kind,country,details)); conn.commit(); conn.close()
def take_pool(kind,country):
    cleanup_pool()
    conn=sqlite3.connect(DB_PATH); conn.row_factory=sqlite3.Row; _pool_init(conn)
    row=conn.execute("SELECT * FROM account_pool WHERE kind=? AND country=? AND used=0 ORDER BY id LIMIT 1",(kind,country)).fetchone()
    if row: conn.execute("UPDATE account_pool SET used=1 WHERE id=?",(row["id"],)); conn.commit()
    conn.close(); return dict(row) if row else None

def cleanup_pool():
    conn=sqlite3.connect(DB_PATH); _pool_init(conn)
    cur=conn.execute("DELETE FROM account_pool WHERE used=0 AND created_at < datetime('now','-6 days')")
    conn.commit(); n=cur.rowcount; conn.close(); return n
def pool_status():
    cleanup_pool()
    conn=sqlite3.connect(DB_PATH); _pool_init(conn)
    rows=conn.execute("SELECT kind,country,COUNT(*) FROM account_pool WHERE used=0 GROUP BY kind,country").fetchall()
    conn.close()
    counts={f"{k}/{c}":n for k,c,n in rows}
    total=sum(counts.values())
    return {"counts":counts,"total":total,"low_stock":total<5,"empty":total==0}


def daily_used(uid, day):
    conn=sqlite3.connect(DB_PATH); c=conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS daily_claims (uid INTEGER, day TEXT, PRIMARY KEY(uid,day))")
    c.execute("SELECT 1 FROM daily_claims WHERE uid=? AND day=?", (uid,day))
    r=c.fetchone(); conn.commit(); conn.close(); return bool(r)

def daily_mark(uid, day):
    conn=sqlite3.connect(DB_PATH); c=conn.cursor()
    c.execute("CREATE TABLE IF NOT EXISTS daily_claims (uid INTEGER, day TEXT, PRIMARY KEY(uid,day))")
    c.execute("INSERT OR IGNORE INTO daily_claims VALUES (?,?)", (uid,day))
    conn.commit(); conn.close()
