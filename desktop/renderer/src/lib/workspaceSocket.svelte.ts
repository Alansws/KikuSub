/**
 * 工作区单一 WebSocket 客户端（`/ws/workspace`）。
 *
 * 走 `?token=` 鉴权与指数退避重连；供 `workspaceSync` 与 `externalProposals` 共用，
 * 消灭前端双定时器高频闲置轮询。
 */

import { wsUrl } from './api';

export type WorkspaceEventType =
  | 'workspace_changed'
  | 'agent_activity'
  | 'proposals_changed'
  | 'job_progress'
  | 'batch_changed'
  | 'assets_changed'
  | 'ui_command'
  | 'connected'
  | 'ping';

export interface WorkspaceEvent {
  type: WorkspaceEventType;
  session_id?: string;
  rev?: number;
  kind?: string;
  domain?: string;
  source?: string;
  path?: string;
  ts?: number;
  [key: string]: unknown;
}

type EventHandler = (ev: WorkspaceEvent) => void;

const INITIAL_BACKOFF_MS = 1000;
const MAX_BACKOFF_MS = 15000;

export const workspaceSocket = $state({
  connected: false,
  connecting: false,
});

const listeners = new Set<EventHandler>();
let uiCommandHandler: EventHandler | null = null;
let socket: WebSocket | null = null;
let reconnectTimer: number | undefined;
let backoffMs = INITIAL_BACKOFF_MS;
let refCount = 0;
let stopped = true;

function clearReconnect(): void {
  if (reconnectTimer !== undefined) {
    window.clearTimeout(reconnectTimer);
    reconnectTimer = undefined;
  }
}

function scheduleReconnect(): void {
  if (stopped || refCount <= 0 || reconnectTimer !== undefined) return;
  const delay = backoffMs;
  backoffMs = Math.min(MAX_BACKOFF_MS, backoffMs * 2);
  reconnectTimer = window.setTimeout(() => {
    reconnectTimer = undefined;
    connect();
  }, delay);
}

function connect(): void {
  if (stopped || refCount <= 0) return;
  if (socket && (socket.readyState === WebSocket.OPEN || socket.readyState === WebSocket.CONNECTING)) {
    return;
  }
  const url = wsUrl('/ws/workspace');
  if (!url || url.startsWith('/')) return;
  workspaceSocket.connecting = true;
  try {
    const ws = new WebSocket(url);
    socket = ws;
    ws.onopen = () => {
      if (socket !== ws) return;
      workspaceSocket.connected = true;
      workspaceSocket.connecting = false;
      backoffMs = INITIAL_BACKOFF_MS;
      clearReconnect();
    };
    ws.onmessage = (msg) => {
      try {
        const ev = JSON.parse(msg.data) as WorkspaceEvent;
        if (!ev || ev.type === 'ping') return;
        if (ev.type === 'ui_command') {
          try {
            uiCommandHandler?.(ev);
          } catch {
            /* UI 指令处理异常不影响其他事件 */
          }
          return;
        }
        for (const fn of listeners) {
          try {
            fn(ev);
          } catch {
            /* 单个订阅者异常不影响其他订阅者 */
          }
        }
      } catch {
        /* 忽略坏帧 */
      }
    };
    ws.onclose = (ev) => {
      if (socket !== ws) return;
      socket = null;
      workspaceSocket.connected = false;
      workspaceSocket.connecting = false;
      // 凭证失效 / 来源被拒：停止自动退避重连，待 sidecar:ready 重新握手或窗口获焦时再连
      if (ev.code === 4401 || ev.code === 4403) return;
      scheduleReconnect();
    };
    ws.onerror = () => {
      // onclose 会随后触发并负责退避重连
    };
  } catch {
    workspaceSocket.connected = false;
    workspaceSocket.connecting = false;
    scheduleReconnect();
  }
}

export function setUiCommandHandler(handler: EventHandler | null): () => void {
  uiCommandHandler = handler;
  return () => {
    if (uiCommandHandler === handler) uiCommandHandler = null;
  };
}

export function onWorkspaceEvent(handler: EventHandler): () => void {
  listeners.add(handler);
  return () => {
    listeners.delete(handler);
  };
}

export function acquireWorkspaceSocket(): void {
  refCount += 1;
  stopped = false;
  connect();
}

export function releaseWorkspaceSocket(): void {
  refCount = Math.max(0, refCount - 1);
  if (refCount > 0) return;
  stopped = true;
  clearReconnect();
  backoffMs = INITIAL_BACKOFF_MS;
  if (socket) {
    const ws = socket;
    socket = null;
    try {
      ws.close();
    } catch {
      /* ignore */
    }
  }
  workspaceSocket.connected = false;
  workspaceSocket.connecting = false;
}

export function ensureWorkspaceSocket(): void {
  if (!stopped && refCount > 0 && !workspaceSocket.connected && !workspaceSocket.connecting) {
    clearReconnect();
    backoffMs = INITIAL_BACKOFF_MS;
    connect();
  }
}

export function reconnectWorkspaceSocket(): void {
  if (stopped || refCount <= 0) return;
  clearReconnect();
  backoffMs = INITIAL_BACKOFF_MS;
  if (socket) {
    const old = socket;
    socket = null;
    workspaceSocket.connected = false;
    workspaceSocket.connecting = false;
    try {
      old.close();
    } catch {
      /* ignore */
    }
  }
  connect();
}
