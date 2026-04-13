/**
 * TTTHERE — AsynapRous Chat Client JavaScript
 *
 * Client-side logic for:
 *   - Session management with cookie-based auth
 *   - Friend system (add/accept/reject)
 *   - Channel listing and switching
 *   - Message display and sending (channels + DM + broadcast)
 *   - Polling for new messages and friend updates
 *   - Notification system
 */

// ============================================================
// State
// ============================================================

let currentUser = sessionStorage.getItem('username') || '';
let sessionToken = '';
let activeTarget = null;  // {id, type: 'private'|'channel'|'broadcast'}
let pollInterval = null;
let lastMessageTimestamp = 0;

function localCookieName() {
    /**
     * Return the cookie name dedicated to the current peer HTTP port.
     * This avoids session collisions between localhost:7001, 7002, etc.
     */
    return 'peer_session_' + window.location.port;
}

// ============================================================
// API Helper
// ============================================================

async function apiPost(url, payload) {
    /**
     * Send a POST request with JSON body.
     * Authentication is handled via RFC 6265 cookies —
     * the browser automatically includes the session cookie
     * set by the server during login.
     */
    var headers = { 'Content-Type': 'application/json' };

    try {
        var res = await fetch(url, {
            method: 'POST',
            headers: headers,
            credentials: 'same-origin',  // RFC 6265: send cookies
            body: JSON.stringify(payload || {})
        });

        if (res.status === 401) {
            // Unauthorized — redirect to login
            handleLogout();
            return { status: 'error', error: 'Unauthorized' };
        }
        return await res.json();
    } catch (e) {
        return { status: 'error', error: e.message };
    }
}

// ============================================================
// Initialization
// ============================================================

document.addEventListener('DOMContentLoaded', function() {
    if (!currentUser) {
        window.location.href = 'login.html';
        return;
    }

    // Try to restore session
    sessionToken = sessionStorage.getItem('session_id') || '';

    document.getElementById('currentUser').textContent =
        'Logged in as: ' + currentUser;

    // Validate session with server
    validateSession();
});

async function validateSession() {
    /**
     * Check if the current session is still valid.
     * If not, redirect to login.
     */
    var data = await apiPost('/check-session', {});
    if (data.status !== 'success' && !data.valid) {
        // Session invalid, but don't redirect immediately
        // Try /me endpoint as well
        var meData = await apiPost('/me', {});
        if (meData.status !== 'success') {
            // Session truly invalid
            handleLogout();
            return;
        }
    }

    // Session valid — initialize app
    initApp();
}

function initApp() {
    /**
     * Initialize the chat application after session validation.
     */
    refreshSidebar();

    // Start polling
    if (pollInterval) clearInterval(pollInterval);
    pollInterval = setInterval(async function() {
        await refreshSidebar();
        if (activeTarget) await fetchMessages();
    }, 3000);
}

// ============================================================
// Sidebar Management
// ============================================================

async function refreshSidebar() {
    /**
     * Refresh all sidebar sections: friends, requests, channels.
     */
    // Load friends + friend requests
    var fData = await apiPost('/friends', {});
    if (fData.status === 'success') {
        renderFriends(fData.friends || [], fData.peer_ips || {});
        renderFriendRequests(fData.friend_requests || []);
        

    }

    // Load channels
    var cData = await apiPost('/channels/list', {});
    if (cData.status === 'success') {
        renderChannels(cData.channels || []);
    }

    // Update broadcast active state
    var broadcastEl = document.getElementById('nav-broadcast');
    if (broadcastEl) {
        broadcastEl.className =
            (activeTarget && activeTarget.id === 'ALL')
                ? 'active' : '';
    }
}

function renderFriends(friends, peerIps) {
    /**
     * Render the friends list in the sidebar.
     */
    var list = document.getElementById('friendList');
    list.innerHTML = '';

    friends.forEach(function(f) {
        var li = document.createElement('li');
        var isActive = (activeTarget
            && activeTarget.id === f
            && activeTarget.type === 'private');
        li.className = isActive ? 'active' : '';
        li.onclick = function() { openChat(f, 'private'); };

        var dot = document.createElement('span');
        var hasIp = peerIps[f] && peerIps[f] !== '';
        dot.className = 'status-dot' + (hasIp ? '' : ' offline');

        var nameSpan = document.createElement('span');
        nameSpan.textContent = f;

        var statusSpan = document.createElement('span');
        statusSpan.className = 'friend-status';
        statusSpan.textContent = hasIp ? peerIps[f] : 'Offline';

        li.appendChild(dot);
        li.appendChild(nameSpan);
        list.appendChild(li);
    });

    if (friends.length === 0) {
        var empty = document.createElement('li');
        empty.className = 'empty-hint';
        empty.textContent = 'No friends yet. Add friends above!';
        list.appendChild(empty);
    }
}

function renderFriendRequests(requests) {
    /**
     * Render pending friend requests in the sidebar.
     */
    var section = document.getElementById('requestsSection');
    var list = document.getElementById('requestList');
    list.innerHTML = '';

    if (requests.length === 0) {
        section.style.display = 'none';
        return;
    }

    section.style.display = '';

    requests.forEach(function(sender) {
        var li = document.createElement('li');
        li.className = 'request-item';

        var nameSpan = document.createElement('span');
        nameSpan.textContent = sender;

        var acceptBtn = document.createElement('button');
        acceptBtn.className = 'btn-accept';
        acceptBtn.textContent = 'Accept';
        acceptBtn.onclick = function(e) {
            e.stopPropagation();
            acceptFriend(sender);
        };

        var rejectBtn = document.createElement('button');
        rejectBtn.className = 'btn-reject';
        rejectBtn.textContent = 'Reject';
        rejectBtn.onclick = function(e) {
            e.stopPropagation();
            rejectFriend(sender);
        };

        li.appendChild(nameSpan);
        li.appendChild(acceptBtn);
        li.appendChild(rejectBtn);
        list.appendChild(li);
    });
}

function renderChannels(channels) {
    /**
     * Render the channels list in the sidebar.
     */
    var list = document.getElementById('channelList');
    list.innerHTML = '';

    // Ensure 'general' is always present
    if (channels.indexOf('general') === -1) {
        channels.unshift('general');
    }

    channels.forEach(function(name) {
        var li = document.createElement('li');
        var isActive = (activeTarget
            && activeTarget.id === name
            && activeTarget.type === 'channel');
        li.className = isActive ? 'active' : '';
        li.onclick = function() { openChat(name, 'channel'); };

        var nameSpan = document.createElement('span');
        nameSpan.className = 'channel-name';
        nameSpan.textContent = name;

        li.appendChild(nameSpan);
        list.appendChild(li);
    });
}

// ============================================================
// Friend System
// ============================================================

async function addFriend() {
    /**
     * Send a friend request to the username in the input field.
     */
    var input = document.getElementById('addFriendInput');
    var username = input.value.trim();
    if (!username) return;

    var res = await apiPost('/add-friend', { target_username: username });
    if (res.status === 'success') {
        showNotification('Friend request sent to ' + username);
    } else {
        showNotification(res.message || res.error || 'Failed to add friend');
    }
    input.value = '';
    refreshSidebar();
}

async function acceptFriend(sender) {
    /**
     * Accept a friend request from the given sender.
     */
    var res = await apiPost('/accept-friend', { sender_username: sender });
    if (res.status === 'success') {
        showNotification('You are now friends with ' + sender);
    } else {
        showNotification(res.message || res.error || 'Failed');
    }
    refreshSidebar();
}

async function rejectFriend(sender) {
    /**
     * Reject a friend request from the given sender.
     */
    var res = await apiPost('/reject-friend', { sender_username: sender });
    showNotification('Friend request from ' + sender + ' rejected');
    refreshSidebar();
}

async function refreshFriends() {
    await refreshSidebar();
}

// ============================================================
// Chat Management
// ============================================================

function openChat(id, type) {
    /**
     * Open a chat view for a friend, channel, or broadcast.
     */
    activeTarget = { id: id, type: type };
    lastMessageTimestamp = 0;

    var title = '';
    if (type === 'broadcast') {
        title = '📢 Public Broadcast';
    } else if (type === 'channel') {
        title = '# ' + id;
    } else {
        title = '@ ' + id;
    }

    document.getElementById('chatTitle').textContent = title;
    document.getElementById('messagesArea').innerHTML = '';
    document.getElementById('memberCount').textContent = '';

    // If opening private chat, do connect-peer
    if (type === 'private' && id !== 'ALL') {
        apiPost('/connect-peer', { target_username: id });
    }

    fetchMessages();
    refreshSidebar();
}

// ============================================================
// Messages
// ============================================================

async function fetchMessages() {
    /**
     * Fetch messages for the current active target.
     */
    if (!activeTarget) return;

    var url, payload;

    if (activeTarget.type === 'channel') {
        url = '/channels/messages';
        payload = { name: activeTarget.id };
    } else {
        url = '/get-msgs';
        payload = { target_username: activeTarget.id };
    }

    var data = await apiPost(url, payload);
    if (data.status !== 'success') return;

    var messages = data.messages || [];
    var area = document.getElementById('messagesArea');
    var isAtBottom = area.scrollHeight - area.scrollTop <= area.clientHeight + 100;

    // Prevent flickering by checking if messages actually changed
    var messagesJson = JSON.stringify(messages);
    if (area.dataset.lastMessages === messagesJson) {
        return; // No change, skip DOM redraw
    }
    area.dataset.lastMessages = messagesJson;

    area.innerHTML = '';

    if (messages.length === 0) {
        area.innerHTML = '<div class="messages-welcome">' +
            '<p>No messages yet. Start the conversation!</p></div>';
        return;
    }

    messages.forEach(function(msg) {
        var sender = msg.from || msg.sender || 'unknown';
        var content = msg.msg || msg.content || '';
        var timestamp = msg.time || msg.timestamp || 0;
        var isSelf = (sender === currentUser);

        var div = document.createElement('div');
        div.className = 'message-item' + (isSelf ? ' own' : '');

        var header = document.createElement('div');
        header.className = 'msg-header';

        var senderEl = document.createElement('span');
        senderEl.className = 'msg-sender';
        senderEl.textContent = sender;

        var timeEl = document.createElement('span');
        timeEl.className = 'msg-time';
        var d = new Date(timestamp * 1000);
        
        var via = msg.via || 'Tracker';
        
        // Normalize P2P names
        if (via.startsWith('P2P-')) {
            via = 'P2P';
        }
        
        var viaClass = (via === 'P2P') ? 'via-p2p' : 'via-tracker';
        var timeStr = d.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' });
        
        timeEl.innerHTML = timeStr + ' <span class="msg-via ' + viaClass + '">[' + via + ']</span>';

        header.appendChild(senderEl);
        header.appendChild(timeEl);

        var body = document.createElement('div');
        body.className = 'msg-body';
        body.textContent = content;

        div.appendChild(header);
        div.appendChild(body);
        area.appendChild(div);
    });

    if (isAtBottom) {
        area.scrollTop = area.scrollHeight;
    }
}

// ============================================================
// Send Message
// ============================================================

async function sendMessage() {
    /**
     * Send a message to the current active target.
     */
    var input = document.getElementById('messageInput');
    var text = input.value.trim();
    if (!text || !activeTarget) return;

    input.value = '';

    var url, payload;

    if (activeTarget.type === 'broadcast') {
        url = '/broadcast';
        payload = { message: text, content: text, sender: currentUser };
    } else if (activeTarget.type === 'channel') {
        url = '/channels/send';
        payload = { name: activeTarget.id, message: text };
    } else {
        // Private / DM
        url = '/send-peer';
        payload = {
            target_username: activeTarget.id,
            message: text,
            sender: currentUser
        };
    }

    var res = await apiPost(url, payload);

    if (res.status !== 'success' && res.error) {
        showNotification(res.error);
        input.value = text;  // put message back
        return;
    }

    // Fetch messages immediately after sending
    setTimeout(fetchMessages, 300);
}

// ============================================================
// Notifications
// ============================================================

function showNotification(text) {
    /**
     * Show a notification banner at the top of chat area.
     */
    var notif = document.getElementById('notification');
    notif.textContent = text;
    notif.className = 'notification';

    setTimeout(function() {
        notif.className = 'notification hidden';
    }, 3000);
}

// ============================================================
// Channel Creation
// ============================================================

function showCreateChannel() {
    document.getElementById('createChannelModal').className = 'modal';
}

function hideCreateChannel() {
    document.getElementById('createChannelModal').className = 'modal hidden';
    document.getElementById('channelName').value = '';
}

async function createChannel() {
    var name = document.getElementById('channelName').value.trim();
    var policy = document.getElementById('channelPolicy').value;

    if (!name) return;

    var res = await apiPost('/channels/create', {
        name: name,
        access_policy: policy
    });

    if (res.status === 'success') {
        hideCreateChannel();
        // Auto-join and select the new channel
        await apiPost('/join-channel', { channel: name });
        openChat(name, 'channel');
        showNotification('Channel #' + name + ' created!');
    } else {
        alert(res.message || res.error || 'Failed to create channel');
    }
}

// ============================================================
// Logout
// ============================================================

async function handleLogout() {
    try {
        await fetch('/logout', {
            method: 'POST',
            credentials: 'same-origin'  // RFC 6265: send cookie
        });
    } catch (e) {
        // Ignore
    }
    sessionStorage.removeItem('username');
    sessionStorage.removeItem('session_id');
    document.cookie = localCookieName() +
        '=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;';
    document.cookie =
        'session_id=; expires=Thu, 01 Jan 1970 00:00:00 UTC; path=/;';
    if (pollInterval) clearInterval(pollInterval);
    window.location.href = 'login.html';
}

/* KTTHERE */
