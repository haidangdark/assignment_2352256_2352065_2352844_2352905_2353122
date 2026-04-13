#
# TTTHERE — Database helper module for AsynapRous chat application
#
# apps.database
# ~~~~~~~~~~~~~~~~~
#
# SQLite database helper for user management, peer tracking, channels,
# messages, and friend system.
# Uses Python standard library sqlite3 with thread-safe access.
#

import sqlite3
import hashlib
import os
import time
import threading

DB_PATH = ":memory:"

# Thread-local storage for connections
_local = threading.local()

# Global in-memory connection (shared across threads)
_global_conn = None
_global_lock = threading.Lock()


def get_connection():
    """Get a shared in-memory database connection.
    
    Uses a single shared connection with thread-locking since
    :memory: databases are not shared across connections.
    """
    global _global_conn
    if _global_conn is None:
        with _global_lock:
            if _global_conn is None:
                _global_conn = sqlite3.connect(
                    ":memory:", check_same_thread=False)
                _global_conn.row_factory = sqlite3.Row
    return _global_conn


def init_db():
    """Initialize database tables."""
    conn = get_connection()
    cursor = conn.cursor()

    cursor.executescript("""
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT UNIQUE NOT NULL,
            password_hash TEXT NOT NULL,
            salt TEXT NOT NULL,
            created_at REAL DEFAULT (strftime('%s','now'))
        );

        CREATE TABLE IF NOT EXISTS peers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            username TEXT NOT NULL,
            ip TEXT NOT NULL,
            port INTEGER NOT NULL,
            status TEXT DEFAULT 'online',
            last_seen REAL DEFAULT (strftime('%s','now')),
            UNIQUE(username)
        );

        CREATE TABLE IF NOT EXISTS channels (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL,
            access_policy TEXT DEFAULT 'public',
            created_by TEXT,
            created_at REAL DEFAULT (strftime('%s','now'))
        );

        CREATE TABLE IF NOT EXISTS channel_members (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER NOT NULL,
            username TEXT NOT NULL,
            role TEXT DEFAULT 'member',
            FOREIGN KEY (channel_id) REFERENCES channels(id),
            UNIQUE(channel_id, username)
        );

        CREATE TABLE IF NOT EXISTS messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            channel_id INTEGER,
            sender TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp REAL DEFAULT (strftime('%s','now')),
            FOREIGN KEY (channel_id) REFERENCES channels(id)
        );

        CREATE TABLE IF NOT EXISTS friends (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user1 TEXT NOT NULL,
            user2 TEXT NOT NULL,
            created_at REAL DEFAULT (strftime('%s','now')),
            UNIQUE(user1, user2)
        );

        CREATE TABLE IF NOT EXISTS friend_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_user TEXT NOT NULL,
            to_user TEXT NOT NULL,
            status TEXT DEFAULT 'pending',
            created_at REAL DEFAULT (strftime('%s','now')),
            UNIQUE(from_user, to_user)
        );

        CREATE TABLE IF NOT EXISTS direct_messages (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            from_user TEXT NOT NULL,
            to_user TEXT NOT NULL,
            content TEXT NOT NULL,
            timestamp REAL DEFAULT (strftime('%s','now'))
        );
    """)
    conn.commit()

    # Create default 'general' channel if not exists
    try:
        cursor.execute(
            "INSERT OR IGNORE INTO channels "
            "(name, access_policy, created_by) VALUES (?, ?, ?)",
            ("general", "public", "system"))
        conn.commit()
    except Exception:
        pass


def hash_password(password, salt=None):
    """Hash password with SHA256 + salt."""
    if salt is None:
        salt = os.urandom(16).hex()
    hashed = hashlib.sha256(
        (salt + password).encode('utf-8')).hexdigest()
    return hashed, salt


def register_user(username, password):
    """Register a new user. Returns (True, msg) or (False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        password_hash, salt = hash_password(password)
        cursor.execute(
            "INSERT INTO users (username, password_hash, salt) "
            "VALUES (?, ?, ?)",
            (username, password_hash, salt)
        )
        conn.commit()
        return True, "User registered successfully"
    except sqlite3.IntegrityError:
        return False, "Username '{}' already exists".format(username)
    except Exception as e:
        return False, str(e)


def verify_user(username, password):
    """Verify user credentials. Returns True/False."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT password_hash, salt FROM users WHERE username = ?",
        (username,))
    row = cursor.fetchone()
    if row is None:
        return False
    stored_hash = row['password_hash']
    salt = row['salt']
    computed_hash, _ = hash_password(password, salt)
    return computed_hash == stored_hash


def user_exists(username):
    """Check if a username exists in the database."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("SELECT id FROM users WHERE username = ?", (username,))
    return cursor.fetchone() is not None


def register_peer(username, ip, port):
    """Register/update peer in tracker."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        INSERT INTO peers (username, ip, port, status, last_seen)
        VALUES (?, ?, ?, 'online', ?)
        ON CONFLICT(username) DO UPDATE SET
            ip = excluded.ip,
            port = excluded.port,
            status = 'online',
            last_seen = excluded.last_seen
    """, (username, ip, port, time.time()))
    conn.commit()


def unregister_peer(username):
    """Set peer status to offline."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "UPDATE peers SET status = 'offline' WHERE username = ?",
        (username,))
    conn.commit()


def get_peer_list():
    """Get all online peers. Auto-marks peers as offline if no
    heartbeat in 30s."""
    conn = get_connection()
    cursor = conn.cursor()

    # Heartbeat timeout: mark stale peers as offline
    timeout = time.time() - 30  # 30 seconds timeout
    cursor.execute(
        "UPDATE peers SET status = 'offline' "
        "WHERE status = 'online' AND last_seen < ?",
        (timeout,))
    conn.commit()

    cursor.execute(
        "SELECT username, ip, port, status FROM peers "
        "WHERE status = 'online'")
    rows = cursor.fetchall()
    return [{"username": r['username'], "ip": r['ip'],
             "port": r['port'], "status": r['status']}
            for r in rows]


def get_peer_info(username):
    """Get IP and port for a specific peer."""
    conn = get_connection()
    cursor = conn.cursor()
    
    # Auto-cleanup stale peers first
    timeout = time.time() - 30
    cursor.execute(
        "UPDATE peers SET status = 'offline' "
        "WHERE status = 'online' AND last_seen < ?",
        (timeout,))
    conn.commit()

    cursor.execute(
        "SELECT ip, port, status FROM peers WHERE username = ?",
        (username,))
    row = cursor.fetchone()
    if row:
        return {"ip": row['ip'], "port": row['port'],
                "status": row['status']}
    return None


def add_peer_to_list(username, ip, port):
    """Add a peer to the active list (alias for register_peer)."""
    register_peer(username, ip, port)


# ============================================================
# Friend System
# ============================================================

def send_friend_request(from_user, to_user):
    """Send a friend request. Returns (True, msg) or (False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()

    # Check if target user exists
    if not user_exists(to_user):
        return False, "User '{}' does not exist".format(to_user)

    # Cannot friend yourself
    if from_user == to_user:
        return False, "Cannot send friend request to yourself"

    # Check if already friends
    if are_friends(from_user, to_user):
        return False, "Already friends with '{}'".format(to_user)

    # Check if request already sent
    cursor.execute(
        "SELECT id FROM friend_requests "
        "WHERE from_user = ? AND to_user = ? AND status = 'pending'",
        (from_user, to_user))
    if cursor.fetchone():
        return False, "Friend request already sent to '{}'".format(to_user)

    # Check if reverse request exists -> auto-accept
    cursor.execute(
        "SELECT id FROM friend_requests "
        "WHERE from_user = ? AND to_user = ? AND status = 'pending'",
        (to_user, from_user))
    if cursor.fetchone():
        # Auto-accept: they already sent us a request
        return accept_friend_request(to_user, from_user)

    try:
        cursor.execute(
            "INSERT INTO friend_requests (from_user, to_user, status) "
            "VALUES (?, ?, 'pending')",
            (from_user, to_user))
        conn.commit()
        return True, "Friend request sent to '{}'".format(to_user)
    except sqlite3.IntegrityError:
        return False, "Friend request already exists"


def accept_friend_request(from_user, to_user):
    """Accept a friend request (to_user accepts from from_user).
    Returns (True, msg) or (False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()

    # Verify the request exists
    cursor.execute(
        "SELECT id FROM friend_requests "
        "WHERE from_user = ? AND to_user = ? AND status = 'pending'",
        (from_user, to_user))
    row = cursor.fetchone()
    if not row:
        return False, "No pending friend request from '{}'".format(from_user)

    # Update request status
    cursor.execute(
        "UPDATE friend_requests SET status = 'accepted' "
        "WHERE from_user = ? AND to_user = ?",
        (from_user, to_user))

    # Add bidirectional friendship (sorted to avoid duplicates)
    u1, u2 = sorted([from_user, to_user])
    try:
        cursor.execute(
            "INSERT OR IGNORE INTO friends (user1, user2) VALUES (?, ?)",
            (u1, u2))
    except sqlite3.IntegrityError:
        pass

    conn.commit()
    return True, "You are now friends with '{}'".format(from_user)


def reject_friend_request(from_user, to_user):
    """Reject a friend request. Returns (True, msg) or (False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "DELETE FROM friend_requests "
        "WHERE from_user = ? AND to_user = ? AND status = 'pending'",
        (from_user, to_user))
    conn.commit()
    return True, "Friend request from '{}' rejected".format(from_user)


def get_friends(username):
    """Get list of friends for a user."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT user1, user2 FROM friends "
        "WHERE user1 = ? OR user2 = ?",
        (username, username))
    rows = cursor.fetchall()
    friends = []
    for r in rows:
        if r['user1'] == username:
            friends.append(r['user2'])
        else:
            friends.append(r['user1'])
    return friends


def get_pending_friend_requests(username):
    """Get pending incoming friend requests for a user."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT from_user, created_at FROM friend_requests "
        "WHERE to_user = ? AND status = 'pending'",
        (username,))
    rows = cursor.fetchall()
    return [{"from": r['from_user'], "created_at": r['created_at']}
            for r in rows]


def are_friends(user1, user2):
    """Check if two users are friends."""
    conn = get_connection()
    cursor = conn.cursor()
    u1, u2 = sorted([user1, user2])
    cursor.execute(
        "SELECT id FROM friends WHERE user1 = ? AND user2 = ?",
        (u1, u2))
    return cursor.fetchone() is not None


def remove_friend(user1, user2):
    """Remove a friendship between two users."""
    conn = get_connection()
    cursor = conn.cursor()
    u1, u2 = sorted([user1, user2])
    cursor.execute(
        "DELETE FROM friends WHERE user1 = ? AND user2 = ?",
        (u1, u2))
    conn.commit()
    return True, "Friendship removed"


# ============================================================
# Direct Messages (P2P message history)
# ============================================================

def save_direct_message(from_user, to_user, content):
    """Save a direct message between two users."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "INSERT INTO direct_messages "
        "(from_user, to_user, content, timestamp) VALUES (?, ?, ?, ?)",
        (from_user, to_user, content, time.time()))
    conn.commit()
    return True


def get_direct_messages(user1, user2, since=0, limit=100):
    """Get direct messages between two users since a timestamp."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute("""
        SELECT id, from_user, to_user, content, timestamp
        FROM direct_messages
        WHERE ((from_user = ? AND to_user = ?)
               OR (from_user = ? AND to_user = ?))
        AND timestamp > ?
        ORDER BY timestamp ASC
        LIMIT ?
    """, (user1, user2, user2, user1, since, limit))
    rows = cursor.fetchall()
    return [{"id": r['id'], "from": r['from_user'], "to": r['to_user'],
             "content": r['content'], "timestamp": r['timestamp']}
            for r in rows]


# ============================================================
# Channel management
# ============================================================

def create_channel(name, access_policy="public", created_by="system"):
    """Create a new channel."""
    conn = get_connection()
    cursor = conn.cursor()
    try:
        cursor.execute(
            "INSERT INTO channels (name, access_policy, created_by) "
            "VALUES (?, ?, ?)",
            (name, access_policy, created_by)
        )
        conn.commit()
        channel_id = cursor.lastrowid
        # Creator auto-joins as owner
        cursor.execute(
            "INSERT INTO channel_members "
            "(channel_id, username, role) VALUES (?, ?, 'owner')",
            (channel_id, created_by)
        )
        conn.commit()
        return True, "Channel created"
    except sqlite3.IntegrityError:
        return False, "Channel already exists"


def get_channels(username=None):
    """Get channels. If username provided, get channels user is member of."""
    conn = get_connection()
    cursor = conn.cursor()
    if username:
        cursor.execute("""
            SELECT c.id, c.name, c.access_policy, c.created_by
            FROM channels c
            JOIN channel_members cm ON c.id = cm.channel_id
            WHERE cm.username = ?
        """, (username,))
    else:
        cursor.execute(
            "SELECT id, name, access_policy, created_by "
            "FROM channels WHERE access_policy = 'public'")
    rows = cursor.fetchall()
    return [{"id": r['id'], "name": r['name'],
             "access_policy": r['access_policy'],
             "created_by": r['created_by']} for r in rows]


def join_channel(channel_name, username):
    """Join a channel. Returns (True/False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, access_policy FROM channels WHERE name = ?",
        (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return False, "Channel not found"
    try:
        cursor.execute(
            "INSERT INTO channel_members "
            "(channel_id, username, role) VALUES (?, ?, 'member')",
            (ch['id'], username)
        )
        conn.commit()
        return True, "Joined channel"
    except sqlite3.IntegrityError:
        return False, "Already a member"


def leave_channel(channel_name, username):
    """Leave a channel."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return False, "Channel not found"
    cursor.execute(
        "DELETE FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], username))
    conn.commit()
    return True, "Left channel"


def check_channel_access(channel_name, username):
    """Check if user has access to channel."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id, access_policy FROM channels WHERE name = ?",
        (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return False
    if ch['access_policy'] == 'public':
        return True
    cursor.execute(
        "SELECT id FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], username))
    return cursor.fetchone() is not None


def get_member_role(channel_name, username):
    """Get the role of a user in a channel. Returns role string or None."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return None
    cursor.execute(
        "SELECT role FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], username))
    row = cursor.fetchone()
    return row['role'] if row else None


def kick_member(channel_name, target_username, requester_username):
    """Kick a user from a channel. Only owner can kick.
    Returns (True/False, msg)."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return False, "Channel not found"

    # Check if requester is owner
    cursor.execute(
        "SELECT role FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], requester_username))
    requester_row = cursor.fetchone()
    if not requester_row or requester_row['role'] != 'owner':
        return False, "Only channel owner can kick members"

    if target_username == requester_username:
        return False, "Cannot kick yourself"

    cursor.execute(
        "SELECT role FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], target_username))
    target_row = cursor.fetchone()
    if not target_row:
        return False, "User is not a member of this channel"

    cursor.execute(
        "DELETE FROM channel_members "
        "WHERE channel_id = ? AND username = ?",
        (ch['id'], target_username))
    conn.commit()
    return True, "User {} has been kicked from {}".format(
        target_username, channel_name)


def update_peer_info(username, ip=None, port=None):
    """Update peer connection info. Uses PUT semantics — partial update."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM peers WHERE username = ?", (username,))
    row = cursor.fetchone()
    if not row:
        return False, "Peer not found"
    updates = []
    params = []
    if ip is not None:
        updates.append("ip = ?")
        params.append(ip)
    if port is not None:
        updates.append("port = ?")
        params.append(int(port))
    updates.append("last_seen = ?")
    params.append(time.time())
    params.append(username)
    cursor.execute(
        "UPDATE peers SET {} WHERE username = ?".format(
            ", ".join(updates)), params)
    conn.commit()
    return True, "Peer info updated"


def save_message(channel_name, sender, content):
    """Save a message to a channel."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return False
    cursor.execute(
        "INSERT INTO messages "
        "(channel_id, sender, content, timestamp) VALUES (?, ?, ?, ?)",
        (ch['id'], sender, content, time.time())
    )
    conn.commit()
    return True


def get_messages(channel_name, since=0, limit=100):
    """Get messages from a channel since a timestamp."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return []
    cursor.execute("""
        SELECT m.id, m.sender, m.content, m.timestamp
        FROM messages m
        WHERE m.channel_id = ? AND m.timestamp > ?
        ORDER BY m.timestamp ASC
        LIMIT ?
    """, (ch['id'], since, limit))
    rows = cursor.fetchall()
    return [{"id": r['id'], "sender": r['sender'],
             "content": r['content'], "timestamp": r['timestamp']}
            for r in rows]


def get_channel_members_list(channel_name):
    """Get members of a channel."""
    conn = get_connection()
    cursor = conn.cursor()
    cursor.execute(
        "SELECT id FROM channels WHERE name = ?", (channel_name,))
    ch = cursor.fetchone()
    if not ch:
        return []
    cursor.execute("""
        SELECT cm.username, cm.role FROM channel_members cm
        WHERE cm.channel_id = ?
    """, (ch['id'],))
    rows = cursor.fetchall()
    return [{"username": r['username'], "role": r['role']}
            for r in rows]

# KTTHERE
