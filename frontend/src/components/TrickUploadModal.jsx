import React, { useState, useEffect, useRef } from 'react';
import { X, Video, Loader2, AtSign, Trash2, MapPin, Move, Maximize2, Minimize2, Play, Pause, Volume2, VolumeX, ZoomIn, ZoomOut } from 'lucide-react';
import axios from 'axios';
import { toast } from './ui/sonner';
import { createPortal } from 'react-dom';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${BACKEND_URL}/api` });
api.interceptors.request.use((config) => {
  const token = localStorage.getItem('token');
  if (token) config.headers.Authorization = `Bearer ${token}`;
  return config;
});

const TRICK_PRESETS = [
  'Nollie', 'Switch', 'Fakie', 'B/S', 'F/S',

];
const QUICK_PICKS = TRICK_PRESETS.slice(0, 8);

const MAX_SECONDS = 15;

const fieldClass =
  'w-full bg-neutral-900/80 text-white border border-neutral-800 focus:border-[#D2FF00]/50 outline-none rounded-xl px-4 text-base transition-colors placeholder:text-neutral-600';

const Label = ({ children, hint }) => (
  <label className="flex items-center gap-1.5 text-xs font-semibold text-neutral-400 mb-2">
    {children}
    {hint && <span className="font-normal text-neutral-600">{hint}</span>}
  </label>
);

function TrickUploadModal({ open, onClose, spot, onUploaded }) {
  const [videoFile, setVideoFile] = useState(null);
  const [videoUrl, setVideoUrl] = useState(null);
  const [duration, setDuration] = useState(0);
  const [videoW, setVideoW] = useState(0);
  const [videoH, setVideoH] = useState(0);
  const [cropX, setCropX] = useState(50);
  const [cropY, setCropY] = useState(50);
  const [cropZoom, setCropZoom] = useState(1);
  const [cropFit, setCropFit] = useState(false);
  const [playing, setPlaying] = useState(true);
  const [muted, setMuted] = useState(true);
  const [isAdjusting, setIsAdjusting] = useState(false);
  const cropBoxRef = useRef(null);
  const previewVideoRef = useRef(null);
  const dragRef = useRef({
    active: false,
    moved: false,
    startX: 0,
    startY: 0,
    startCropX: 50,
    startCropY: 50,
    pinching: false,
    startDist: 0,
    startZoom: 1,
  });
  const [trickName, setTrickName] = useState('');
  const [caption, setCaption] = useState('');
  const [tags, setTags] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const [progress, setProgress] = useState(0);
  const [error, setError] = useState('');
  const fileRef = useRef(null);
  const [selectedSpot, setSelectedSpot] = useState(spot || null);
  const [spotsList, setSpotsList] = useState([]);
  const [spotQuery, setSpotQuery] = useState('');

  useEffect(() => {
    setSelectedSpot(spot || null);
    if (open && !spot) {
      api.get('/spots').then((r) => setSpotsList(r.data || [])).catch(() => {});
    }
  }, [open, spot]);

  useEffect(() => {
    if (!open) {
      setVideoFile(null); setVideoUrl(null); setDuration(0);
      setVideoW(0); setVideoH(0); setCropX(50); setCropY(50); setCropZoom(1); setCropFit(false);
      setPlaying(true); setMuted(true); setIsAdjusting(false);
      setTrickName(''); setCaption(''); setTags('');
      setError(''); setProgress(0); setSubmitting(false);
      if (fileRef.current) fileRef.current.value = '';
    }
  }, [open]);

  useEffect(() => {
    return () => { if (videoUrl) URL.revokeObjectURL(videoUrl); };
  }, [videoUrl]);

  if (!open) return null;

  const clearVideo = () => {
    setVideoFile(null); setVideoUrl(null); setDuration(0); setVideoW(0); setVideoH(0);
    setCropX(50); setCropY(50); setCropZoom(1); setCropFit(false); setPlaying(true); setError('');
    if (fileRef.current) fileRef.current.value = '';
  };

  const getCropMetrics = (zoomVal = cropZoom) => {
    const ratio = videoW > 0 && videoH > 0 ? videoW / videoH : 1;
    const baseW = ratio >= 1 ? 100 * ratio : 100;
    const baseH = ratio >= 1 ? 100 : 100 / ratio;
    const renderedW = baseW * zoomVal;
    const renderedH = baseH * zoomVal;
    const overflowW = Math.max(0, renderedW - 100);
    const overflowH = Math.max(0, renderedH - 100);
    return { renderedW, renderedH, overflowW, overflowH };
  };

  const clampZoom = (z) => Math.max(1, Math.min(3, Number(z.toFixed(2))));

  const togglePlay = () => {
    const v = previewVideoRef.current;
    if (!v) return;
    if (v.paused) {
      v.play().catch(() => {});
      setPlaying(true);
    } else {
      v.pause();
      setPlaying(false);
    }
  };

  const panBy = (dx, dy, startCX, startCY) => {
    const box = cropBoxRef.current?.getBoundingClientRect();
    const size = box ? box.width : 320;
    const { overflowW, overflowH } = getCropMetrics();
    if (overflowW > 0.5) {
      const pxRangeW = (size * overflowW) / 100;
      const nextX = Math.max(0, Math.min(100, startCX - (dx / pxRangeW) * 100));
      setCropX(nextX);
    }
    if (overflowH > 0.5) {
      const pxRangeH = (size * overflowH) / 100;
      const nextY = Math.max(0, Math.min(100, startCY - (dy / pxRangeH) * 100));
      setCropY(nextY);
    }
  };

  const handleCropPointerDown = (e) => {
    if (e.pointerType === 'touch') return;
    dragRef.current = {
      ...dragRef.current,
      active: true,
      moved: false,
      startX: e.clientX,
      startY: e.clientY,
      startCropX: cropX,
      startCropY: cropY,
    };
    if (!cropFit) setIsAdjusting(true);
  };

  const handleCropPointerMove = (e) => {
    if (e.pointerType === 'touch' || !dragRef.current.active) return;
    const dx = e.clientX - dragRef.current.startX;
    const dy = e.clientY - dragRef.current.startY;
    if (Math.hypot(dx, dy) > 4) dragRef.current.moved = true;
    if (!cropFit && dragRef.current.moved) {
      panBy(dx, dy, dragRef.current.startCropX, dragRef.current.startCropY);
    }
  };

  const handleCropPointerUp = (e) => {
    if (e.pointerType === 'touch' || !dragRef.current.active) return;
    const wasTap = !dragRef.current.moved;
    dragRef.current.active = false;
    setIsAdjusting(false);
    if (wasTap) togglePlay();
  };

  const handleCropTouchStart = (e) => {
    if (e.touches.length === 2) {
      const d = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
      dragRef.current.pinching = true;
      dragRef.current.active = false;
      dragRef.current.startDist = d || 1;
      dragRef.current.startZoom = cropFit ? 1 : cropZoom;
      setIsAdjusting(true);
      if (cropFit) setCropFit(false);
    } else if (e.touches.length === 1) {
      dragRef.current = {
        ...dragRef.current,
        active: true,
        moved: false,
        pinching: false,
        startX: e.touches[0].clientX,
        startY: e.touches[0].clientY,
        startCropX: cropX,
        startCropY: cropY,
      };
      if (!cropFit) setIsAdjusting(true);
    }
  };

  const handleCropTouchMove = (e) => {
    if (dragRef.current.pinching && e.touches.length === 2) {
      const d = Math.hypot(
        e.touches[0].clientX - e.touches[1].clientX,
        e.touches[0].clientY - e.touches[1].clientY
      );
      const nextZoom = clampZoom(dragRef.current.startZoom * (d / dragRef.current.startDist));
      setCropZoom(nextZoom);
    } else if (dragRef.current.active && e.touches.length === 1) {
      const dx = e.touches[0].clientX - dragRef.current.startX;
      const dy = e.touches[0].clientY - dragRef.current.startY;
      if (Math.hypot(dx, dy) > 5) dragRef.current.moved = true;
      if (!cropFit && dragRef.current.moved) {
        panBy(dx, dy, dragRef.current.startCropX, dragRef.current.startCropY);
      }
    }
  };

  const handleCropTouchEnd = (e) => {
    if (dragRef.current.pinching && e.touches.length < 2) {
      dragRef.current.pinching = false;
      setIsAdjusting(false);
      return;
    }
    if (dragRef.current.active && e.touches.length === 0) {
      const wasTap = !dragRef.current.moved;
      dragRef.current.active = false;
      setIsAdjusting(false);
      if (wasTap) togglePlay();
    }
  };

  const handleCropWheel = (e) => {
    e.preventDefault();
    if (cropFit && e.deltaY < 0) setCropFit(false);
    const next = clampZoom(cropZoom + (e.deltaY < 0 ? 0.12 : -0.12));
    setCropZoom(next);
  };

  const pickVideo = (e) => {
    const f = e.target.files?.[0];
    if (!f) return;
    if (f.size > 50 * 1024 * 1024) { setError('Video too big (max 50MB)'); return; }
    setError('');
    if (videoUrl) URL.revokeObjectURL(videoUrl);
    const url = URL.createObjectURL(f);
    setVideoFile(f);
    setVideoUrl(url);
    setCropX(50); setCropY(50); setCropZoom(1); setCropFit(false); setPlaying(true);

    const probeUrl = URL.createObjectURL(f);
    const v = document.createElement('video');
    v.preload = 'metadata';
    v.onloadedmetadata = () => {
      const d = v.duration || 0;
      setDuration(d);
      setVideoW(v.videoWidth || 0);
      setVideoH(v.videoHeight || 0);
      if (d > MAX_SECONDS + 0.5) {
        setError(`Clip is ${d.toFixed(1)}s, max is ${MAX_SECONDS}s. Trim it first.`);
      }
      URL.revokeObjectURL(probeUrl);
    };
    v.src = probeUrl;
  };

  const submit = async () => {
    if (submitting) return;
    if (!videoFile) { setError('Pick a video first'); return; }
    if (!trickName.trim()) { setError('Pick a trick name'); return; }
    if (duration < 1 || duration > MAX_SECONDS) {
      setError(`Video must be 1–${MAX_SECONDS} seconds`); return;
    }
    setSubmitting(true); setError(''); setProgress(0);

    const fd = new FormData();
    fd.append('video', videoFile);
    fd.append('trick_name', trickName.trim());
    fd.append('caption', caption.trim());
    if (selectedSpot?.id) fd.append('spot_id', selectedSpot.id);
    fd.append('tagged_users', tags);
    fd.append('duration_seconds', duration.toFixed(2));
    fd.append('crop_x', String(Math.round(cropX)));
    fd.append('crop_y', String(Math.round(cropY)));
    fd.append('crop_zoom', String(cropZoom));
    fd.append('crop_fit', cropFit ? 'true' : 'false');

    try {
      const res = await api.post('/tricks', fd, {
        headers: { 'Content-Type': 'multipart/form-data' },
        onUploadProgress: (e) => {
          if (e.total) setProgress(Math.round((e.loaded / e.total) * 100));
        },
      });
      toast.success(`Trick landed! +${res.data.earned} DFQ`);
      onUploaded?.(res.data.trick);
      onClose();
    } catch (e) {
      setError(e.response?.data?.detail || 'Upload failed');
    } finally {
      setSubmitting(false);
    }
  };

  const canSubmit = !submitting && videoFile && trickName.trim() && duration >= 1 && duration <= MAX_SECONDS;

  return createPortal(
    <div
      data-testid="trick-upload-modal"
      className="fixed inset-0 z-[10000] flex items-end sm:items-center justify-center bg-black/80 backdrop-blur-sm sm:px-4"
      onClick={onClose}
    >
      <div
        className="w-full max-w-md bg-[#09090b] border border-neutral-800 rounded-t-3xl sm:rounded-3xl relative max-h-[94vh] overflow-x-hidden overflow-y-auto shadow-2xl shadow-black"
        style={{ paddingBottom: 'env(safe-area-inset-bottom)' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="absolute -top-20 -right-0 w-56 h-56 rounded-full bg-[#D2FF00]/10 blur-3xl pointer-events-none" />

        <div className="sticky top-0 z-10 bg-[#09090b]/90 backdrop-blur-xl px-5 pt-3 pb-4 border-b border-neutral-900">
          <div className="mx-auto w-10 h-1 rounded-full bg-neutral-800 mb-3 sm:hidden" />
          <div className="flex items-start justify-between gap-3">
            <div className="min-w-0">
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-[#00D2FF] truncate max-w-full">
                <MapPin size={12} /> {selectedSpot?.name || 'Street / Freestyle (optional spot)'}
              </span>
              <h2 className="text-2xl font-black tracking-tight text-white leading-tight">Land a trick</h2>
            </div>
            <button
              onClick={onClose}
              data-testid="trick-upload-close"
              className="w-10 h-10 shrink-0 rounded-full bg-neutral-900 border border-neutral-800 text-neutral-400 hover:text-white flex items-center justify-center transition-colors"
              aria-label="Close"
            >
              <X size={18} />
            </button>
          </div>
          <div className="mt-3 flex gap-2">
            <span className="px-2.5 h-6 inline-flex items-center rounded-full bg-[#D2FF00]/10 text-[#D2FF00] text-[11px] font-semibold">{selectedSpot ? '+5 DFQ with spot' : '+2 DFQ freestyle'}</span>
            <span className="px-2.5 h-6 inline-flex items-center rounded-full bg-neutral-900 text-neutral-400 text-[11px] font-semibold">5 a day max</span>
            <span className="px-2.5 h-6 inline-flex items-center rounded-full bg-neutral-900 text-neutral-400 text-[11px] font-semibold">Up to {MAX_SECONDS}s</span>
          </div>
        </div>

        <div className="relative px-5 pt-5 pb-5 space-y-5">
          <div>
            <input ref={fileRef} type="file" accept="video/*" onChange={pickVideo} data-testid="trick-video-input" className="hidden" />

            {videoUrl ? (() => {
              const { renderedW, renderedH, overflowW, overflowH } = getCropMetrics();
              const offsetX = -(overflowW * cropX) / 100;
              const offsetY = -(overflowH * cropY) / 100;
              return (
              <div>
                <div
                  ref={cropBoxRef}
                  onPointerDown={handleCropPointerDown}
                  onPointerMove={handleCropPointerMove}
                  onPointerUp={handleCropPointerUp}
                  onPointerCancel={() => { dragRef.current.active = false; setIsAdjusting(false); }}
                  onTouchStart={handleCropTouchStart}
                  onTouchMove={handleCropTouchMove}
                  onTouchEnd={handleCropTouchEnd}
                  onWheel={handleCropWheel}
                  style={{ touchAction: 'none', cursor: cropFit ? 'pointer' : isAdjusting ? 'grabbing' : 'grab' }}
                  className="relative rounded-2xl border border-neutral-800 aspect-square bg-[#09090b] overflow-hidden select-none"
                >
                  {cropFit ? (
                    <video
                      ref={previewVideoRef}
                      src={videoUrl}
                      autoPlay
                      loop
                      playsInline
                      muted={muted}
                      className="w-full h-full object-contain pointer-events-none"
                    />
                  ) : (
                    <video
                      ref={previewVideoRef}
                      src={videoUrl}
                      autoPlay
                      loop
                      playsInline
                      muted={muted}
                      className="absolute max-w-none max-h-none pointer-events-none"
                      style={{
                        width: `${renderedW}%`,
                        height: `${renderedH}%`,
                        left: `${offsetX}%`,
                        top: `${offsetY}%`,
                        objectFit: 'cover',
                      }}
                    />
                  )}

                  {/* Instagram-style 3x3 framing grid while dragging/zooming */}
                  <div className={`absolute inset-0 pointer-events-none transition-opacity duration-150 ${isAdjusting ? 'opacity-100' : 'opacity-0'}`}>
                    <div className="absolute left-1/3 top-0 bottom-0 w-px bg-white/30" />
                    <div className="absolute left-2/3 top-0 bottom-0 w-px bg-white/30" />
                    <div className="absolute top-1/3 left-0 right-0 h-px bg-white/30" />
                    <div className="absolute top-2/3 left-0 right-0 h-px bg-white/30" />
                  </div>

                  {/* Center play/pause indicator when paused */}
                  {!playing && (
                    <div className="absolute inset-0 flex items-center justify-center bg-black/25 pointer-events-none">
                      <div className="w-12 h-12 rounded-full bg-black/70 backdrop-blur-md flex items-center justify-center text-white">
                        <Play size={20} fill="white" />
                      </div>
                    </div>
                  )}

                  <button
                    type="button"
                    onPointerDown={(e) => e.stopPropagation()}
                    onTouchStart={(e) => e.stopPropagation()}
                    onClick={clearVideo}
                    className="absolute top-3 right-3 z-20 w-9 h-9 rounded-full bg-black/70 backdrop-blur-md text-white hover:text-[#FF3366] flex items-center justify-center transition-colors"
                    data-testid="trick-video-clear"
                    aria-label="Remove"
                  >
                    <Trash2 size={16} />
                  </button>

                  {duration > 0 && (
                    <div
                      data-testid="trick-video-duration"
                      className={`absolute top-3 left-3 z-20 px-2.5 h-7 inline-flex items-center rounded-full backdrop-blur-md text-xs font-semibold pointer-events-none ${duration > MAX_SECONDS ? 'bg-[#FF3366]/80 text-white' : 'bg-black/70 text-white'}`}
                    >
                      {duration.toFixed(1)}s · {cropFit ? 'Fit' : `${cropZoom.toFixed(1)}x`}
                    </div>
                  )}

                  {/* Bottom-left Instagram Fit / Square Toggle */}
                  <button
                    type="button"
                    onPointerDown={(e) => e.stopPropagation()}
                    onTouchStart={(e) => e.stopPropagation()}
                    onClick={() => setCropFit((f) => !f)}
                    data-testid="trick-crop-fit-toggle"
                    aria-label={cropFit ? 'Switch to 1:1 crop' : 'Fit full clip'}
                    className={`absolute bottom-3 left-3 z-20 h-8 px-2.5 rounded-full backdrop-blur-md border text-[11px] font-bold flex items-center gap-1.5 transition-colors ${cropFit ? 'bg-[#D2FF00] text-black border-[#D2FF00]' : 'bg-black/70 text-white border-white/15 hover:border-white/40'}`}
                  >
                    {cropFit ? <Minimize2 size={13} /> : <Maximize2 size={13} />}
                    <span>{cropFit ? '1:1 Crop' : 'Fit Full'}</span>
                  </button>

                  {/* Bottom-right Mute + Play controls */}
                  <div
                    className="absolute bottom-3 right-3 z-20 flex items-center gap-1.5"
                    onPointerDown={(e) => e.stopPropagation()}
                    onTouchStart={(e) => e.stopPropagation()}
                  >
                    <button
                      type="button"
                      onClick={() => setMuted((m) => !m)}
                      className="w-8 h-8 rounded-full bg-black/70 backdrop-blur-md text-white flex items-center justify-center"
                      aria-label={muted ? 'Unmute' : 'Mute'}
                    >
                      {muted ? <VolumeX size={14} /> : <Volume2 size={14} className="text-[#D2FF00]" />}
                    </button>
                    <button
                      type="button"
                      onClick={togglePlay}
                      className="w-8 h-8 rounded-full bg-black/70 backdrop-blur-md text-white flex items-center justify-center"
                      aria-label={playing ? 'Pause' : 'Play'}
                    >
                      {playing ? <Pause size={14} /> : <Play size={14} />}
                    </button>
                  </div>
                </div>

                {/* Quick Zoom & Pan Bar */}
                <div className="mt-2.5 flex items-center justify-between gap-2 px-3 py-2 rounded-xl bg-neutral-950 border border-neutral-800/80 text-xs text-neutral-400">
                  <span className="flex items-center gap-1.5 text-[11px] truncate">
                    <Move size={12} className="text-[#D2FF00] shrink-0" />
                    {cropFit ? 'Showing full clip (tap Fit for 1:1 crop)' : 'Drag to position · Pinch or tap to zoom'}
                  </span>
                  {!cropFit && (
                    <div className="flex items-center gap-1 shrink-0">
                      <button
                        type="button"
                        onClick={() => setCropZoom((z) => clampZoom(z - 0.25))}
                        disabled={cropZoom <= 1}
                        className="w-7 h-7 rounded-lg bg-neutral-900 border border-neutral-800 text-white flex items-center justify-center disabled:opacity-35"
                        aria-label="Zoom out"
                      >
                        <ZoomOut size={13} />
                      </button>
                      <button
                        type="button"
                        onClick={() => { setCropZoom(1); setCropX(50); setCropY(50); }}
                        className="px-2 h-7 rounded-lg bg-neutral-900 border border-neutral-800 text-[11px] font-mono text-[#D2FF00]"
                      >
                        {cropZoom.toFixed(1)}x
                      </button>
                      <button
                        type="button"
                        onClick={() => setCropZoom((z) => clampZoom(z + 0.25))}
                        disabled={cropZoom >= 3}
                        className="w-7 h-7 rounded-lg bg-neutral-900 border border-neutral-800 text-white flex items-center justify-center disabled:opacity-35"
                        aria-label="Zoom in"
                      >
                        <ZoomIn size={13} />
                      </button>
                    </div>
                  )}
                </div>
              </div>
              );
            })() : (
              <button
                onClick={() => fileRef.current?.click()}
                data-testid="trick-video-pick"
                className="group w-full rounded-2xl border border-dashed border-neutral-700 hover:border-[#D2FF00]/60 bg-neutral-950 aspect-[4/3] flex flex-col items-center justify-center gap-3 transition-colors active:scale-[0.99]"
              >
                <div className="w-14 h-14 rounded-full bg-[#D2FF00]/10 text-[#D2FF00] flex items-center justify-center group-hover:scale-105 transition-transform">
                  <Video size={24} />
                </div>
                <div className="text-center">
                  <span className="block text-sm font-semibold text-white">Record or upload a clip</span>
                  <span className="block text-xs text-neutral-500 mt-0.5">Max {MAX_SECONDS} seconds · 50MB</span>
                </div>
              </button>
            )}
            <p className="text-[11px] text-neutral-600 mt-2">Any format works. SOLRIDE converts your clip so it plays on every phone and browser.</p>
          </div>
                      {/* Optional Spot Picker when opened from Tricks Feed */}
          {!spot && (
            <div>
              <Label hint="optional · +5 DFQ if tagged"><MapPin size={12} /> Tag a Spot</Label>
              {selectedSpot ? (
                <div className="flex items-center justify-between bg-neutral-900 border border-[#D2FF00]/40 rounded-xl px-4 h-11">
                  <span className="text-sm font-bold text-[#D2FF00] truncate">{selectedSpot.name}</span>
                  <button type="button" onClick={() => setSelectedSpot(null)} className="text-xs text-neutral-400 hover:text-white">Remove</button>
                </div>
              ) : (
                <div className="space-y-2">
                  <input
                    value={spotQuery}
                    onChange={(e) => setSpotQuery(e.target.value)}
                    placeholder="Search a skate spot..."
                    className={`${fieldClass} h-11`}
                  />
                  {spotsList.length > 0 && (
                    <div className="max-h-32 overflow-y-auto space-y-1 rounded-xl border border-neutral-900 p-1 bg-neutral-950">
                      {spotsList
                        .filter((s) => !spotQuery.trim() || s.name.toLowerCase().includes(spotQuery.trim().toLowerCase()))
                        .slice(0, 12)
                        .map((s) => (
                          <button
                            key={s.id}
                            type="button"
                            onClick={() => { setSelectedSpot(s); setSpotQuery(''); }}
                            className="w-full text-left px-3 py-2 rounded-lg text-xs text-neutral-300 hover:bg-neutral-900 hover:text-[#D2FF00] flex items-center justify-between"
                          >
                            <span className="truncate font-semibold">{s.name}</span>
                            <span className="text-[10px] text-neutral-500 uppercase">{s.spot_type}</span>
                          </button>
                        ))}
                    </div>
                  )}
                </div>
              )}
            </div>
          )}
          <div>
            <Label>Trick name</Label>
            <input
              value={trickName}
              onChange={(e) => setTrickName(e.target.value)}
              placeholder="Kickflip, 360 flip, Bluntslide..."
              maxLength={60}
              list="trick-presets"
              data-testid="trick-name-input"
              className={`${fieldClass} h-12`}
            />
            <datalist id="trick-presets">
              {TRICK_PRESETS.map((t) => <option key={t} value={t} />)}
            </datalist>
            <div className="mt-2 flex-wrap gap-2">
              {QUICK_PICKS.map((t) => (
                <button
                  key={t}
                  type="button"
                  onClick={() => setTrickName(t)}
                  data-testid={`trick-preset-${t.toLowerCase().replace(/\s+/g, '-')}`}
                  className={`shrink-0 px-3 h-9 rounded-full border text-xs font-semibold transition-colors ${trickName === t ? 'bg-[#D2FF00]/15 border-[#D2FF00]/50 text-[#D2FF00]' : 'bg-neutral-900 border-neutral-800 text-neutral-400 hover:text-white'}`}
                >
                  {t}
                </button>
              ))}
            </div>
          </div>

          <div>
            <Label hint="optional">Caption</Label>
            <textarea
              value={caption}
              onChange={(e) => setCaption(e.target.value)}
              placeholder="First try..."
              rows={2}
              maxLength={280}
              data-testid="trick-caption"
              className={`${fieldClass} py-3 resize-none`}
            />
          </div>

          <div>
            <Label hint="comma separated"><AtSign size={12} /> Tag riders</Label>
            <input
              value={tags}
              onChange={(e) => setTags(e.target.value)}
              placeholder="kfly, bones, purple_thang"
              maxLength={200}
              autoCapitalize="off"
              autoCorrect="off"
              data-testid="trick-tags"
              className={`${fieldClass} h-12`}
            />
          </div>

          {error && (
            <div data-testid="trick-error" className="rounded-xl text-[#FF3366] text-sm font-medium border border-[#FF3366]/30 bg-[#FF3366]/10 px-4 py-3">
              {error}
            </div>
          )}

          {submitting && progress > 0 && (
            <div data-testid="trick-upload-progress">
              <div className="h-1.5 rounded-full bg-neutral-800 overflow-hidden">
                <div className="h-full rounded-full bg-[#D2FF00] transition-all" style={{ width: `${progress}%` }} />
              </div>
              <div className="text-xs text-neutral-500 mt-1.5">
                {progress < 100 ? `Uploading ${progress}%` : 'Converting your clip...'}
              </div>
            </div>
          )}

          <button
            onClick={submit}
            disabled={!canSubmit}
            data-testid="trick-submit"
            className="w-full bg-[#D2FF00] text-black hover:bg-[#c2eb00] disabled:opacity-40 disabled:cursor-not-allowed font-semibold tracking-wide rounded-full h-14 text-base shadow-[0_0_24px_rgba(210,255,0,0.15)] active:scale-[0.98] transition-all flex items-center justify-center gap-2"
          >
            {submitting ? (<><Loader2 size={18} className="animate-spin" /> Landing...</>) : (selectedSpot ? 'Land it · +5 DFQ' : 'Post clip · +2 DFQ')}
          </button>
        </div>
      </div>
    </div>,
    document.body
  );
}

export default TrickUploadModal;