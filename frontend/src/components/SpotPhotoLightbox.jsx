import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';

export default function SpotPhotoLightbox({ photos = [], index = 0, spotName = '', onClose }) {
  const [currentIndex, setCurrentIndex] = useState(index);
  const [scale, setScale] = useState(1);
  const [pos, setPos] = useState({ x: 0, y: 0 });

  const containerRef = useRef(null);
  const imgRef = useRef(null);
  const lastTapRef = useRef(0);

  const stateRef = useRef({
    scale: 1,
    pos: { x: 0, y: 0 },
    startX: 0,
    startY: 0,
    swipeStartX: 0,
    swipeStartY: 0,
    initialDist: 0,
    initialScale: 1,
    isPinching: false,
    justPinchedTime: 0,
    isMouseDown: false,
  });

  stateRef.current.scale = scale;
  stateRef.current.pos = pos;

  const clampPos = (newX, newY, currentScale) => {
    if (!containerRef.current || !imgRef.current || currentScale <= 1) {
      return { x: 0, y: 0 };
    }
    const rect = imgRef.current.getBoundingClientRect();
    const baseW = rect.width / (currentScale || 1);
    const baseH = rect.height / (currentScale || 1);
    const maxX = Math.max(0, (baseW * currentScale - containerRef.current.clientWidth) / 2);
    const maxY = Math.max(0, (baseH * currentScale - containerRef.current.clientHeight) / 2);

    return {
      x: Math.min(Math.max(newX, -maxX), maxX),
      y: Math.min(Math.max(newY, -maxY), maxY),
    };
  };

  const resetZoom = () => {
    setScale(1);
    setPos({ x: 0, y: 0 });
  };

  useEffect(() => {
    const handleKeyDown = (e) => {
      if (e.key === 'Escape') onClose();
      else if (e.key === 'ArrowRight' && currentIndex < photos.length - 1) {
        resetZoom();
        setCurrentIndex((i) => i + 1);
      } else if (e.key === 'ArrowLeft' && currentIndex > 0) {
        resetZoom();
        setCurrentIndex((i) => i - 1);
      }
    };
    window.addEventListener('keydown', handleKeyDown);
    return () => window.removeEventListener('keydown', handleKeyDown);
  }, [currentIndex, photos.length, onClose]);

  const handleWheel = (e) => {
    e.preventDefault();
    e.stopPropagation();
    const delta = -e.deltaY * 0.003;
    const newScale = Math.min(Math.max(scale + delta, 1), 4);
    setScale(newScale);
    if (newScale <= 1) {
      setPos({ x: 0, y: 0 });
    } else {
      setPos((p) => clampPos(p.x, p.y, newScale));
    }
  };

  const handleDoubleTap = (e) => {
    e.stopPropagation();
    const now = Date.now();
    if (now - lastTapRef.current < 320) {
      if (scale > 1) {
        resetZoom();
      } else {
        setScale(2.5);
      }
    }
    lastTapRef.current = now;
  };

  const handleTouchStart = (e) => {
    if (e.touches.length === 2) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      stateRef.current.initialDist = Math.hypot(dx, dy);
      stateRef.current.initialScale = scale;
      stateRef.current.isPinching = true;
    } else if (e.touches.length === 1) {
      stateRef.current.startX = e.touches[0].clientX - pos.x;
      stateRef.current.startY = e.touches[0].clientY - pos.y;
      stateRef.current.swipeStartX = e.touches[0].clientX;
      stateRef.current.swipeStartY = e.touches[0].clientY;
    }
  };

  const handleTouchMove = (e) => {
    if (e.touches.length === 2 && stateRef.current.isPinching) {
      const dx = e.touches[0].clientX - e.touches[1].clientX;
      const dy = e.touches[0].clientY - e.touches[1].clientY;
      const dist = Math.hypot(dx, dy);
      const factor = dist / (stateRef.current.initialDist || 1);
      const newScale = Math.min(Math.max(stateRef.current.initialScale * factor, 1), 4);
      setScale(newScale);
      setPos((p) => clampPos(p.x, p.y, newScale));
    } else if (e.touches.length === 1 && scale > 1) {
      const rawX = e.touches[0].clientX - stateRef.current.startX;
      const rawY = e.touches[0].clientY - stateRef.current.startY;
      setPos(clampPos(rawX, rawY, scale));
    }
  };

  const handleTouchEnd = (e) => {
    if (stateRef.current.isPinching) {
      stateRef.current.isPinching = false;
      stateRef.current.justPinchedTime = Date.now();
      if (scale < 1.05) resetZoom();
      return;
    }

    if (Date.now() - stateRef.current.justPinchedTime < 350) return;

    if (scale <= 1) {
      resetZoom();
      const endX = e.changedTouches[0] ? e.changedTouches[0].clientX : 0;
      const endY = e.changedTouches[0] ? e.changedTouches[0].clientY : 0;
      const diffX = endX - stateRef.current.swipeStartX;
      const diffY = endY - stateRef.current.swipeStartY;

      if (diffY > 80 && Math.abs(diffX) < 55) {
        onClose();
        return;
      }
      if (diffX < -50 && currentIndex < photos.length - 1) {
        resetZoom();
        setCurrentIndex(currentIndex + 1);
      } else if (diffX > 50 && currentIndex > 0) {
        resetZoom();
        setCurrentIndex(currentIndex - 1);
      }
    }
  };

  const handleMouseDown = (e) => {
    if (scale > 1) {
      stateRef.current.isMouseDown = true;
      stateRef.current.startX = e.clientX - pos.x;
      stateRef.current.startY = e.clientY - pos.y;
    }
  };

  const handleMouseMove = (e) => {
    if (stateRef.current.isMouseDown && scale > 1) {
      const rawX = e.clientX - stateRef.current.startX;
      const rawY = e.clientY - stateRef.current.startY;
      setPos(clampPos(rawX, rawY, scale));
    }
  };

  const handleMouseUp = () => {
    stateRef.current.isMouseDown = false;
  };

  const prevPhoto = (e) => {
    e.stopPropagation();
    if (currentIndex > 0) {
      resetZoom();
      setCurrentIndex(currentIndex - 1);
    }
  };

  const nextPhoto = (e) => {
    e.stopPropagation();
    if (currentIndex < photos.length - 1) {
      resetZoom();
      setCurrentIndex(currentIndex + 1);
    }
  };

  if (!photos || photos.length === 0) return null;

  return createPortal(
    <div
      className="fixed inset-0 z-[10000] bg-black/95 flex flex-col justify-between p-4 backdrop-blur-md select-none touch-none"
      onClick={onClose}
      onWheel={handleWheel}
      onMouseUp={handleMouseUp}
    >
      {/* Top Header Bar */}
      <div
        className="flex items-center justify-between z-30 px-2"
        style={{ paddingTop: 'calc(env(safe-area-inset-top) + 12px)' }}
        onClick={(e) => e.stopPropagation()}
      >
        <div className="flex items-center gap-2">
          <span className="text-xs font-black uppercase tracking-widest text-[#D2FF00]">
            {currentIndex + 1} / {photos.length}
          </span>
          <span className="text-[11px] text-neutral-500 font-bold hidden sm:inline">
            · Double-tap / Scroll to zoom · Drag to pan
          </span>
        </div>
        <button
          onClick={onClose}
          className="w-9 h-9 rounded-full bg-neutral-900 border border-neutral-700 text-white flex items-center justify-center text-base hover:bg-neutral-800 active:scale-90 transition-transform"
          aria-label="Close photo viewer"
        >
          ✕
        </button>
      </div>

      {/* Main Interactive Stage with SOLRIDE Stamp Above */}
      <div
        ref={containerRef}
        className="flex-1 flex flex-col items-center justify-center relative w-full h-full overflow-hidden gap-3"
        onClick={handleDoubleTap}
        onMouseDown={handleMouseDown}
        onMouseMove={handleMouseMove}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        onTouchEnd={handleTouchEnd}
        style={{ cursor: scale > 1 ? 'grab' : 'zoom-in' }}
      >
        {/* SOLRIDE Logo & Spot Name Stamp for Clean Screenshots */}
        <div className="flex flex-col items-center pointer-events-none z-20 shrink-0">
          <span className="text-xl font-black italic tracking-tighter bg-gradient-to-br from-[#D2FF00] to-white bg-clip-text text-transparent pr-1 leading-none">
            SOLRIDE
          </span>
          {spotName && (
            <span className="text-[10px] font-bold uppercase tracking-[0.2em] text-neutral-400 mt-1 max-w-[260px] truncate">
              {spotName}
            </span>
          )}
        </div>

        {currentIndex > 0 && (
          <button
            onClick={prevPhoto}
            className="hidden sm:flex absolute left-4 z-30 w-11 h-11 rounded-full bg-black/60 border border-neutral-800 text-white items-center justify-center hover:bg-[#D2FF00] hover:text-black hover:border-transparent transition-all active:scale-90 shadow-xl"
            title="Previous (Left Arrow)"
          >
            ←
          </button>
        )}

        <img
          ref={imgRef}
          src={photos[currentIndex]}
          alt={spotName}
          style={{
            transform: `translate3d(${pos.x}px, ${pos.y}px, 0) scale(${scale})`,
            transition: stateRef.current.isPinching || stateRef.current.isMouseDown ? 'none' : 'transform 0.2s cubic-bezier(0.2, 0, 0, 1)',
          }}
          className="max-w-full max-h-[72vh] object-contain rounded-2xl shadow-2xl pointer-events-none"
        />

        {currentIndex < photos.length - 1 && (
          <button
            onClick={nextPhoto}
            className="hidden sm:flex absolute right-4 z-30 w-11 h-11 rounded-full bg-black/60 border border-neutral-800 text-white items-center justify-center hover:bg-[#D2FF00] hover:text-black hover:border-transparent transition-all active:scale-90 shadow-xl"
            title="Next (Right Arrow)"
          >
            →
          </button>
        )}
      </div>

      {/* Bottom Dot Navigation */}
      <div
        className="flex justify-center gap-1.5 py-4 z-30"
        style={{ paddingBottom: 'calc(env(safe-area-inset-bottom) + 12px)' }}
        onClick={(e) => e.stopPropagation()}
      >
        {photos.map((_, idx) => (
          <button
            key={idx}
            onClick={() => { resetZoom(); setCurrentIndex(idx); }}
            className={`h-2 rounded-full transition-all ${idx === currentIndex ? 'bg-[#D2FF00] w-6' : 'bg-neutral-700 w-2 hover:bg-neutral-500'}`}
          />
        ))}
      </div>
    </div>,
    document.body
  );
}
