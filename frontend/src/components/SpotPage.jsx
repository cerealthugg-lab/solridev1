import React, { useEffect, useState } from 'react';
import { useParams, useNavigate, Link } from 'react-router-dom';
import axios from 'axios';
import { ArrowLeft, MapPin, Navigation, Video, Flame, Sparkles, Trophy, Share2 } from 'lucide-react';
import TrickCard from './TrickCard';
import TrickUploadModal from './TrickUploadModal';
import { toast } from './ui/sonner';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${BACKEND_URL}/api` });
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

export default function SpotPage({ currentUser }) {
  const { spotId } = useParams();
  const navigate = useNavigate();
  const [spot, setSpot] = useState(null);
  const [tricks, setTricks] = useState([]);
  const [sort, setSort] = useState('fresh');
  const [loading, setLoading] = useState(true);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [tippedIds, setTippedIds] = useState(new Set());
  const [savedIds, setSavedIds] = useState(new Set());

  useEffect(() => {
    setLoading(true);
    Promise.all([
      api.get(`/spots/${spotId}`),
      api.get(`/tricks/spot/${spotId}`),
      api.get('/tricks/my-tips').catch(() => ({ data: {} })),
      api.get('/tricks/my-saves').catch(() => ({ data: {} })),
    ])
      .then(([sRes, tRes, tipRes, saveRes]) => {
        setSpot(sRes.data);
        setTricks(tRes.data || []);
        setTippedIds(new Set(tipRes.data?.tipped_trick_ids || []));
        setSavedIds(new Set(saveRes.data?.saved_trick_ids || []));
      })
      .catch(() => toast.error("Couldn't load spot"))
      .finally(() => setLoading(false));
  }, [spotId]);

  const sortedTricks = sort === 'top'
    ? [...tricks].sort((a, b) => (b.tips_received || 0) - (a.tips_received || 0))
    : tricks;

  const topClip = [...tricks].sort((a, b) => (b.tips_received || 0) - (a.tips_received || 0))[0];

  const handleShare = () => {
    const url = window.location.href;
    if (navigator.share) {
      navigator.share({ title: spot?.name || 'SOLRIDE Spot', url }).catch(() => {});
    } else {
      navigator.clipboard?.writeText(url);
      toast.success('Spot link copied!');
    }
  };

  if (loading) {
    return (
      <div className="min-h-[60vh] flex items-center justify-center">
        <div className="w-7 h-7 border-2 border-neutral-800 border-t-[#D2FF00] rounded-full animate-spin" />
      </div>
    );
  }

  if (!spot) {
    return (
      <div className="max-w-md mx-auto py-20 text-center space-y-3">
        <p className="text-neutral-400">Spot not found.</p>
        <button onClick={() => navigate('/spots')} className="px-4 py-2 rounded-full bg-[#D2FF00] text-black text-xs font-black uppercase">Back to Map</button>
      </div>
    );
  }

  return (
    <div className="max-w-2xl mx-auto pb-16 space-y-5" style={{ paddingTop: 'env(safe-area-inset-top)' }}>
      {/* Top Bar */}
      <div className="flex items-center justify-between">
        <button onClick={() => navigate(-1)} className="w-10 h-10 rounded-full bg-neutral-900 border border-neutral-800 flex items-center justify-center text-white">
          <ArrowLeft size={18} />
        </button>
        <button onClick={handleShare} className="px-3.5 h-9 rounded-full bg-neutral-900 border border-neutral-800 text-xs font-bold text-neutral-300 flex items-center gap-1.5">
          <Share2 size={14} /> Share
        </button>
      </div>

      {/* Spot Hero Card */}
      <div className="bg-neutral-950 border border-neutral-800 rounded-3xl overflow-hidden">
        {spot.photos?.length > 0 && (
          <div className="flex overflow-x-auto gap-2 snap-x p-3 pb-0">
            {spot.photos.map((p, i) => (
              <img key={i} src={p} alt={spot.name} className="w-72 h-56 object-cover rounded-2xl shrink-0 snap-center" />
            ))}
          </div>
        )}
        <div className="p-5 space-y-4">
          <div className="flex items-start justify-between gap-3">
            <div>
              <span className="text-[10px] font-black uppercase tracking-widest px-2.5 py-0.5 rounded-full bg-[#D2FF00]/15 text-[#D2FF00]">
                {spot.spot_type}
              </span>
              <h1 className="text-2xl font-black text-white mt-2">{spot.name}</h1>
              <p className="text-xs text-neutral-500 mt-1">
                Added by <Link to={`/skater/${spot.user_id}`} className="text-[#D2FF00] font-semibold">@{spot.user_id}</Link>
              </p>
            </div>
            <div className="text-right shrink-0">
              <div className="text-xl font-black text-white">{tricks.length}</div>
              <div className="text-[10px] uppercase tracking-wider text-neutral-500 font-bold">Clips</div>
            </div>
          </div>

          {spot.description && <p className="text-sm text-neutral-300 leading-relaxed">{spot.description}</p>}

          {topClip && (topClip.tips_received || 0) > 0 && (
            <div className="flex items-center gap-2 px-3 py-2 rounded-xl bg-[#D2FF00]/10 border border-[#D2FF00]/25 text-xs">
              <Trophy size={14} className="text-[#D2FF00] shrink-0" />
              <span className="text-neutral-300 truncate">
                Top clip: <strong className="text-white">{topClip.trick_name}</strong> by <span className="text-[#D2FF00]">@{topClip.user_id}</span> ({topClip.tips_received} DFQ)
              </span>
            </div>
          )}

          <div className="flex gap-2">
            <button
              onClick={() => setUploadOpen(true)}
              className="flex-1 h-11 rounded-full bg-[#D2FF00] text-black text-xs font-black uppercase tracking-wider flex items-center justify-center gap-1.5"
            >
              <Video size={14} /> Land a Trick · +5 DFQ
            </button>
            <button
              onClick={() => window.open(`https://www.google.com/maps/dir/?api=1&destination=${spot.lat},${spot.lng}`, '_blank')}
              className="px-4 h-11 rounded-full bg-neutral-900 border border-neutral-800 text-white text-xs font-bold flex items-center gap-1.5"
            >
              <Navigation size={14} className="text-[#D2FF00]" /> Go
            </button>
          </div>
        </div>
      </div>

      {/* Clips Sort Switch */}
      <div className="flex items-center justify-between px-1">
        <h2 className="text-sm font-black uppercase tracking-wider text-white flex items-center gap-1.5">
          <MapPin size={14} className="text-[#D2FF00]" /> All Landed Clips
        </h2>
        <div className="flex bg-neutral-900 p-1 rounded-full border border-neutral-800">
          <button onClick={() => setSort('fresh')} className={`px-3 h-7 rounded-full text-[11px] font-black uppercase flex items-center gap-1 ${sort === 'fresh' ? 'bg-[#D2FF00] text-black' : 'text-neutral-400'}`}>
            <Sparkles size={11} /> Fresh
          </button>
          <button onClick={() => setSort('top')} className={`px-3 h-7 rounded-full text-[11px] font-black uppercase flex items-center gap-1 ${sort === 'top' ? 'bg-[#D2FF00] text-black' : 'text-neutral-400'}`}>
            <Flame size={11} /> Top
          </button>
        </div>
      </div>

      {sortedTricks.length === 0 ? (
        <div className="p-10 rounded-2xl border border-dashed border-neutral-800 text-center text-sm text-neutral-500">
          No clips landed here yet. Be the first!
        </div>
      ) : (
        <div className="space-y-4">
          {sortedTricks.map((t) => (
            <div key={t.id} className="rounded-2xl border border-neutral-800/80 overflow-hidden bg-neutral-950">
              <TrickCard
                trick={t}
                currentUsername={currentUser?.username}
                tippedByMe={tippedIds.has(t.id)}
                savedByMe={savedIds.has(t.id)}
                onTipped={(id) => setTippedIds((p) => new Set(p).add(id))}
                onSaved={(id, s) => setSavedIds((p) => { const n = new Set(p); s ? n.add(id) : n.delete(id); return n; })}
                onDeleted={(id) => setTricks((p) => p.filter((x) => x.id !== id))}
              />
            </div>
          ))}
        </div>
      )}

      <TrickUploadModal
        open={uploadOpen}
        onClose={() => setUploadOpen(false)}
        spot={spot}
        onUploaded={(newTrick) => setTricks((p) => [newTrick, ...p])}
      />
    </div>
  );
}