import { useState, useCallback, useEffect, useRef, useMemo } from "react";
import { ToastContext } from "./ToastContext";
import { CheckCircle, XCircle, AlertTriangle, Info, X } from "lucide-react";

let nextToastId = 0;

const MAX_VISIBLE_TOASTS = 3;
const DEFAULT_DURATIONS = {
  success: 2200,
  info: 2800,
  warning: 4200,
  error: 6000,
};

const icons = {
  success: <CheckCircle size={18} />,
  error: <XCircle size={18} />,
  warning: <AlertTriangle size={18} />,
  info: <Info size={18} />,
};

const colors = {
  success: { bg: "#f0fdf4", border: "#86efac", text: "#166534", icon: "#16a34a" },
  error: { bg: "#fef2f2", border: "#fca5a5", text: "#991b1b", icon: "#dc2626" },
  warning: { bg: "#fffbeb", border: "#fcd34d", text: "#92400e", icon: "#d97706" },
  info: { bg: "#eff6ff", border: "#93c5fd", text: "#1e40af", icon: "#2563eb" },
};

export function ToastProvider({ children }) {
  const [toasts, setToasts] = useState([]);
  const toastsRef = useRef([]);
  const timersRef = useRef({});

  const remove = useCallback((id) => {
    setToasts((prev) => {
      const next = prev.filter((toast) => toast.id !== id);
      toastsRef.current = next;
      return next;
    });
    if (timersRef.current[id]) {
      clearTimeout(timersRef.current[id]);
      delete timersRef.current[id];
    }
  }, []);

  const toast = useCallback(
    (message, type = "info", duration = DEFAULT_DURATIONS[type] ?? 2800) => {
      const current = toastsRef.current;
      const duplicate = current.find((item) => item.message === message && item.type === type);
      const id = duplicate?.id || ++nextToastId;
      let next = duplicate
        ? current.map((item) => (
          item.id === id ? { ...item, duration, entering: false } : item
        ))
        : [...current, { id, message, type, duration, entering: true }];

      if (next.length > MAX_VISIBLE_TOASTS) {
        const removed = next.slice(0, next.length - MAX_VISIBLE_TOASTS);
        removed.forEach((item) => {
          if (timersRef.current[item.id]) {
            clearTimeout(timersRef.current[item.id]);
            delete timersRef.current[item.id];
          }
        });
        next = next.slice(-MAX_VISIBLE_TOASTS);
      }

      if (timersRef.current[id]) {
        clearTimeout(timersRef.current[id]);
        delete timersRef.current[id];
      }

      toastsRef.current = next;
      setToasts(next);

      if (duration > 0) {
        timersRef.current[id] = setTimeout(() => remove(id), duration);
      }
      return id;
    },
    [remove],
  );

  const success = useCallback((msg) => toast(msg, "success"), [toast]);
  const error = useCallback((msg) => toast(msg, "error"), [toast]);
  const warning = useCallback((msg) => toast(msg, "warning"), [toast]);
  const info = useCallback((msg) => toast(msg, "info"), [toast]);

  useEffect(() => {
    const enteringIds = toasts.filter((item) => item.entering).map((item) => item.id);
    if (!enteringIds.length) return undefined;
    const timer = setTimeout(() => {
      setToasts((prev) => {
        const next = prev.map((item) => (
          enteringIds.includes(item.id) ? { ...item, entering: false } : item
        ));
        toastsRef.current = next;
        return next;
      });
    }, 50);
    return () => clearTimeout(timer);
  }, [toasts]);

  useEffect(() => (
    () => {
      Object.values(timersRef.current).forEach(clearTimeout);
      timersRef.current = {};
    }
  ), []);

  const value = useMemo(
    () => ({ toast, success, error, warning, info }),
    [toast, success, error, warning, info],
  );

  return (
    <ToastContext.Provider value={value}>
      {children}
      <div className="toast-container" aria-live="polite" aria-atomic="false">
        {toasts.map((item) => (
          <div
            key={item.id}
            className={`toast toast-${item.type} ${item.entering ? "toast-entering" : ""}`}
            style={{
              background: colors[item.type].bg,
              borderColor: colors[item.type].border,
            }}
          >
            <span style={{ color: colors[item.type].icon, display: "flex", flexShrink: 0 }}>
              {icons[item.type]}
            </span>
            <span style={{ color: colors[item.type].text, fontSize: "0.84rem", fontWeight: 500, flex: 1 }}>
              {item.message}
            </span>
            <button className="toast-close" type="button" aria-label="关闭提示" onClick={() => remove(item.id)}>
              <X size={14} />
            </button>
            {item.duration > 0 && (
              <div
                className="toast-progress"
                style={{
                  animationDuration: `${item.duration}ms`,
                  background: colors[item.type].border,
                }}
              />
            )}
          </div>
        ))}
      </div>
    </ToastContext.Provider>
  );
}
