// Kênh sự kiện WebSocket tự nối lại (docs/agent-flow.md §6.11). Không đụng DOM để chạy thử được bằng node.

export const RETRY_MS = [1000, 2000, 5000, 10000, 15000];
export const PING_MS = 25000; // server trả "pong"; máy ngủ hay đứt mạng thì onclose có thể không bao giờ tới
export const SILENT_MS = 60000;

/**
 * `connect()`: WebSocket mới. `onEvent(event)`. `onStatus(on)`.
 * `onResume()`: vừa nối lại sau khi đứt; sự kiện lúc đứt đã mất nên phải đọc lại trạng thái. Lỗi thì nối lại nữa.
 */
export function createEventStream({ connect, onEvent, onStatus, onResume }) {
  let socket = null;
  let timer = 0;
  let pulse = 0;
  let heard = 0;
  let failures = 0;
  let wanted = false;
  let missed = false; // đã đứt ít nhất một lần từ lần đọc lại gần nhất

  function drop() {
    clearTimeout(timer);
    clearInterval(pulse);
    const old = socket;
    socket = null; // onclose tới muộn của kết nối cũ không được tính
    if (old) old.close();
  }

  function lost() {
    drop();
    missed = true;
    onStatus(false);
    if (!wanted) return;
    timer = setTimeout(open, RETRY_MS[Math.min(failures, RETRY_MS.length - 1)]);
    failures += 1;
  }

  function open() {
    drop();
    const mine = connect();
    socket = mine;
    heard = Date.now();
    pulse = setInterval(() => {
      if (Date.now() - heard > SILENT_MS) lost();
      else if (mine.readyState === 1) mine.send("ping");
    }, PING_MS);
    mine.onopen = async () => {
      if (socket !== mine) return;
      heard = Date.now();
      onStatus(true);
      if (missed) {
        try {
          await onResume();
        } catch {
          if (socket === mine) lost();
          return;
        }
        if (socket !== mine) return;
        missed = false;
      }
      failures = 0;
    };
    mine.onclose = () => {
      if (socket === mine) lost();
    };
    mine.onmessage = (message) => {
      if (socket !== mine) return;
      heard = Date.now();
      const event = JSON.parse(message.data);
      if (event.type !== "pong") onEvent(event);
    };
  }

  return {
    /** Mở kênh mới (đổi project): không tính là nối lại. */
    start() {
      wanted = true;
      missed = false;
      failures = 0;
      open();
    },
    /** Có mạng lại hoặc quay lại trang: đang chờ nối thì nối ngay. */
    wake() {
      if (wanted && !socket) open();
    },
  };
}
