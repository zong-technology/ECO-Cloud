-- 控制库 v1 的向后兼容扩展。无记录的现有终端保持原授权。
CREATE TABLE IF NOT EXISTS light_devices (
    device_id TEXT PRIMARY KEY REFERENCES devices(id) ON DELETE CASCADE,
    request_id TEXT, expires INTEGER, acknowledged TEXT,
    free_heap INTEGER, rssi INTEGER, uptime INTEGER, sampled_at TEXT
);
