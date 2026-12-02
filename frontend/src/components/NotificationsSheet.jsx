import React, { useEffect, useState } from 'react';
import { createPortal } from 'react-dom';
import { Link } from 'react-router-dom';
import axios from 'axios';
import { Bell, X, Flame, MessageCircle, MapPin, Send } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${BACKEND_URL}/api` });
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

const SEEN_KEY = 'solride_notif_seen_at';

export function NotificationBellButton() {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState([]);
  const [unread, setUnread] = useState(0);

  const load = () => {
    api.get('/notifications')
      .then((res) => {
        const list = res.data || [];
        setItems(list);
        const seenAt = localStorage.getItem(SEEN_KEY) || '';
        setUnread(list.filter((i) => i.unread || (seenAt ? (i.created_at || '') > seenAt : true)).length);
      })
      .catch(() => {});
  };

  useEffect(() => {
    load();
    const id = setInterval(() => { if (!document.hidden) load(); }, 30000);
    return () => clearInterval(id);
  }, []);

  const handleOpen = () => {
    setOpen(true);
    localStorage.setItem(SEEN_KEY, new Date().toISOString());
    setUnread(0);
  };

  const iconFor = (type) => {
    if (type === 'hype') return <Flame size={15} className="text-[#D2FF00]" />;
    if (type === 'comment') return <MessageCircle size={15} className="text-[#00D2FF]" />;
    if (type === 'dm') return <Send size={15} className="text-[#FF3366]" />;
    return <MapPin size={15} className="text-[#D2FF00]" />;
  };

  return (
    <>
      <button
        onClick={handleOpen}
        aria-label="Notifications"
        className="relative w-10 h-10 rounded-full bg-neutral-900 border border-neutral-800 text-white flex items-center justify-center hover:border-[#D2FF00]/50 transition-colors"
      >
        <Bell size={18} />
        {unread > 0 && (
          <span className="absolute -top-0.5 -right-0.5 min-w-[18px] h-[18px] px-1 rounded-full bg-[#FF3366] text-white text-[10px] font-black flex items-center justify-center">
            {unread > 9 ? '9+' : unread}
          </span>
        )}
      </button>

      {open && createPortal(
        <div className="fixed inset-0 z-[10000] bg-black/80 backdrop-blur-sm flex items-end sm:items-center justify-center sm:px-4" onClick={() => setOpen(false)}>
          <div
            className="w-full max-w-md bg-[#09090b] border border-neutral-800 rounded-t-3xl sm:rounded-3xl max-h-[82vh] flex flex-col overflow-hidden shadow-2xl"
            style={{ paddingBottom: 'calc(env(safe-area-inset-bottom) + 8px)' }}
            onClick={(e) => e.stopPropagation()}
          >
            <div className="mx-auto w-10 h-1 rounded-full bg-neutral-800 mt-3 sm:hidden shrink-0" />
            <div className="flex items-center justify-between p-4 border-b border-neutral-900 shrink-0">
              <h3 className="text-sm font-black uppercase tracking-wider text-white flex items-center gap-2">
                <Bell size={16} className="text-[#D2FF00]" /> Activity
              </h3>
              <button onClick={() => setOpen(false)} className="w-8 h-8 rounded-full bg-neutral-900 text-neutral-400 hover:text-white flex items-center justify-center">
                <X size={16} />
              </button>
            </div>
            <div className="overflow-y-auto divide-y divide-neutral-900 flex-1">
              {items.length === 0 ? (
                <div className="p-10 text-center text-xs text-neutral-500">No activity yet.</div>
              ) : items.map((n) => (
                <Link
                  key={n.id}
                  to={n.link || '/tricks'}
                  onClick={() => setOpen(false)}
                  className="flex items-start gap-3 p-4 hover:bg-neutral-900/60 transition-colors"
                >
                  <div className="w-8 h-8 rounded-full bg-neutral-900 flex items-center justify-center shrink-0 mt-0.5">
                    {iconFor(n.type)}
                  </div>
                  <div className="min-w-0 flex-1">
                    <p className="text-xs text-neutral-200 leading-relaxed">
                      <span className="font-bold text-white">@{n.actor}</span> {n.text}
                    </p>
                  </div>
                </Link>
              ))}
            </div>
          </div>
        </div>,
        document.body
      )}
    </>
  );
}