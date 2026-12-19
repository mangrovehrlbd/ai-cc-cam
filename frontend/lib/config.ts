/** Backend API base URL, e.g. http://localhost:8000/api/v1 (NEXT_PUBLIC_API_URL). */
export const API_URL = (process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000/api/v1").replace(/\/+$/, "");

/** WebSocket URL of the backend live feed (same host as the API). */
export const WS_URL = `${API_URL.replace(/^http/, "ws")}/ws/dashboard`;
