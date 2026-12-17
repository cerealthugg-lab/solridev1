import React, { useEffect, useState } from 'react';
import { useNavigate } from 'react-router-dom';
import axios from 'axios';
import { ArrowLeft, ShoppingBag, Wrench, CheckCircle2, Coins, Loader2, Package } from 'lucide-react';
import { toast } from './ui/sonner';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${BACKEND_URL}/api` });
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export default function ShopPage({ user, fetchUser }) {
  const navigate = useNavigate();
  const [items, setItems] = useState([]);
  const [orders, setOrders] = useState([]);
  const [contact, setContact] = useState(user?.email ? `${user.email} (@${user.username})` : '');
  const [buyingId, setBuyingId] = useState(null);
  const [imgError, setImgError] = useState(false);

  const load = () => {
    api.get('/shop/items').then((r) => setItems(r.data || [])).catch(() => {});
    api.get('/shop/orders').then((r) => setOrders(r.data || [])).catch(() => {});
  };

  useEffect(() => { load(); }, []);

  const buy = async (item) => {
    if (buyingId) return;
    if ((user?.wallet_balance || 0) < item.price) {
      toast.error(`Need ${item.price} DFQ to claim this item`);
      return;
    }
    if (!contact.trim() || contact.trim().length < 3) {
      toast.error('Enter your IG, email, or delivery info first');
      return;
    }
    setBuyingId(item.id);
    try {
      const { data } = await api.post('/shop/buy', {
        item_id: item.id,
        contact_note: contact.trim(),
      });
      toast.success(`Claimed ${item.name}!`);
      setOrders((prev) => [data.order, ...prev]);
      fetchUser?.();
    } catch (e) {
      toast.error(e.response?.data?.detail || 'Purchase failed');
    } finally {
      setBuyingId(null);
    }
  };

  return (
    <div className="space-y-5 pb-12" data-testid="shop-page">
      {/* Header */}
      <div className="flex items-center justify-between pt-2">
        <div className="flex items-center gap-3">
          <button
            onClick={() => navigate('/')}
            className="w-10 h-10 rounded-full bg-neutral-900 border border-neutral-800 flex items-center justify-center text-white active:scale-90 transition-transform"
            aria-label="Back"
          >
            <ArrowLeft size={18} />
          </button>
          <div>
            <p className="text-[10px] font-bold uppercase tracking-widest text-neutral-500">SOLRIDE Gear</p>
            <h1 className="text-2xl font-black tracking-tight text-white flex items-center gap-2">
              Shop <ShoppingBag size={18} className="text-[#D2FF00]" />
            </h1>
          </div>
        </div>
        <div className="px-3.5 py-1.5 rounded-full bg-neutral-950 border border-neutral-800 flex items-center gap-1.5">
          <Coins size={14} className="text-[#D2FF00]" />
          <span className="text-sm font-black text-white">{(user?.wallet_balance || 0).toFixed(2)}</span>
          <span className="text-[10px] font-bold text-[#D2FF00]">DFQ</span>
        </div>
      </div>

      {/* Product Showcase */}
      {items.map((item) => {
        const canAfford = (user?.wallet_balance || 0) >= item.price;
        const busy = buyingId === item.id;
        return (
          <div
            key={item.id}
            data-testid={`shop-item-${item.id}`}
            className="rounded-3xl bg-neutral-950 border border-neutral-800 overflow-hidden shadow-2xl"
          >
            {/* 3D GIF Stage */}
            <div className="relative aspect-square bg-[#09090b] flex items-center justify-center overflow-hidden border-b border-neutral-900">
              <div className="absolute w-56 h-56 rounded-full bg-[#D2FF00]/15 blur-3xl pointer-events-none" />
                            {!imgError ? (
                /\.(mp4|webm|mov)$/i.test(item.image || '') ? (
                  <video
                    src={item.image}
                    autoPlay
                    loop
                    muted
                    playsInline
                    preload="auto"
                    onError={() => setImgError(true)}
                    className="relative z-10 w-full h-full object-contain p-6 pointer-events-none"
                  />
                ) : (
                  <img
                    src={item.image}
                    alt={item.name}
                    onError={() => setImgError(true)}
                    className="relative z-10 w-full h-full object-contain p-6"
                  />
                )
              ) : (
                <div className="relative z-10 flex flex-col items-center gap-2 text-neutral-600">
                  <Wrench size={56} className="text-[#D2FF00]" />
                  <span className="text-[10px] font-mono uppercase">3D Tool Preview</span>
                </div>
              )}
              {item.badge && (
                <span className="absolute top-4 left-4 z-20 px-3 py-1 rounded-full bg-[#D2FF00] text-black text-[10px] font-black uppercase tracking-wider">
                  {item.badge}
                </span>
              )}
              <span className="absolute bottom-4 right-4 z-20 px-3.5 py-1.5 rounded-full bg-black/80 backdrop-blur-md border border-[#D2FF00]/40 text-sm font-black text-[#D2FF00]">
                {item.price} DFQ
              </span>
            </div>

            {/* Info & Checkout */}
            <div className="p-5 space-y-4">
              <div>
                <h2 className="text-xl font-black text-white tracking-tight">{item.name}</h2>
                <p className="text-xs font-semibold text-[#D2FF00] mt-0.5">{item.subtitle}</p>
                <p className="text-sm text-neutral-400 mt-2 leading-relaxed">{item.description}</p>
              </div>

              <div className="space-y-1.5">
                <label className="text-[10px] font-bold uppercase tracking-widest text-neutral-500">
                  Contact / Delivery Details
                </label>
                <input
                  value={contact}
                  onChange={(e) => setContact(e.target.value)}
                  placeholder="IG @handle, email, or city/address..."
                  data-testid="shop-contact-input"
                  className="w-full h-11 px-4 rounded-xl bg-neutral-900/80 border border-neutral-800 focus:border-[#D2FF00]/50 text-sm text-white placeholder:text-neutral-600 outline-none"
                />
              </div>

              <button
                onClick={() => buy(item)}
                disabled={busy || !canAfford}
                data-testid={`shop-buy-${item.id}`}
                className="w-full h-12 rounded-full bg-[#D2FF00] text-black hover:bg-[#c2eb00] disabled:bg-neutral-900 disabled:text-neutral-500 font-black uppercase tracking-wider text-sm flex items-center justify-center gap-2 active:scale-[0.98] transition-all"
              >
                {busy ? (
                  <><Loader2 size={16} className="animate-spin" /> Processing...</>
                ) : canAfford ? (
                  <>Redeem for {item.price} DFQ</>
                ) : (
                  <>Need {(item.price - (user?.wallet_balance || 0)).toFixed(2)} more DFQ</>
                )}
              </button>
            </div>
          </div>
        );
      })}

      {/* Orders History */}
      {orders.length > 0 && (
        <div className="space-y-3 pt-2">
          <h3 className="text-xs font-black uppercase tracking-widest text-neutral-400 flex items-center gap-1.5">
            <Package size={14} className="text-[#D2FF00]" /> Your Claims ({orders.length})
          </h3>
          <div className="rounded-2xl bg-neutral-950 border border-neutral-800 divide-y divide-neutral-900">
            {orders.map((o) => (
              <div key={o.id} className="p-4 flex items-center justify-between gap-3">
                <div className="min-w-0">
                  <div className="text-sm font-bold text-white flex items-center gap-1.5">
                    <CheckCircle2 size={14} className="text-[#D2FF00] shrink-0" />
                    <span className="truncate">{o.item_name}</span>
                  </div>
                  <p className="text-xs text-neutral-500 truncate mt-0.5">{o.contact_note}</p>
                </div>
                <div className="text-right shrink-0">
                  <span className="text-xs font-black text-[#D2FF00]">-{o.price_dfq} DFQ</span>
                  <div className="text-[10px] uppercase font-bold text-neutral-500">{o.status}</div>
                </div>
              </div>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}