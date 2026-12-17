import React, { useEffect, useState } from 'react';
import { Link, useNavigate } from 'react-router-dom';
import axios from 'axios';
import { ArrowLeft, Newspaper, ArrowUpRight } from 'lucide-react';

const BACKEND_URL = process.env.REACT_APP_BACKEND_URL || '';
const api = axios.create({ baseURL: `${BACKEND_URL}/api` });

const TAGS = ['All', 'Update', 'Flow', 'Drop'];

const tagColor = (tag) => {
  if (tag === 'Drop') return 'bg-[#D2FF00]/15 text-[#D2FF00] border-[#D2FF00]/30';
  if (tag === 'Flow') return 'bg-[#FF3366]/15 text-[#FF3366] border-[#FF3366]/30';
  return 'bg-[#00D2FF]/15 text-[#00D2FF] border-[#00D2FF]/30';
};

export default function NewsPage() {
  const navigate = useNavigate();
  const [items, setItems] = useState([]);
  const [filter, setFilter] = useState('All');
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    api.get('/news')
      .then((r) => setItems(r.data || []))
      .catch(() => setItems([]))
      .finally(() => setLoading(false));
  }, []);

  const visible = filter === 'All' ? items : items.filter((n) => n.tag === filter);

  return (
    <div className="space-y-5 pb-12" data-testid="news-page">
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
            <p className="text-[10px] font-bold uppercase tracking-widest text-neutral-500">SOLRIDE Dispatch</p>
            <h1 className="text-2xl font-black tracking-tight text-white flex items-center gap-2">
              News <Newspaper size={18} className="text-[#D2FF00]" />
            </h1>
          </div>
        </div>
      </div>

      {/* Category Pills */}
      <div className="flex gap-2 overflow-x-auto no-scrollbar">
        {TAGS.map((t) => (
          <button
            key={t}
            onClick={() => setFilter(t)}
            className={`px-3.5 h-8 rounded-full text-xs font-black uppercase tracking-wider border transition-colors whitespace-nowrap ${
              filter === t
                ? 'bg-[#D2FF00] text-black border-[#D2FF00]'
                : 'bg-neutral-950 text-neutral-400 border-neutral-800 hover:text-white'
            }`}
          >
            {t}
          </button>
        ))}
      </div>

      {/* News List */}
      {loading ? (
        <div className="py-16 flex justify-center">
          <div className="w-6 h-6 border-2 border-neutral-800 border-t-[#D2FF00] rounded-full animate-spin" />
        </div>
      ) : visible.length === 0 ? (
        <div className="rounded-2xl bg-neutral-950 border border-neutral-800 p-10 text-center text-xs text-neutral-500">
          No news in this category yet.
        </div>
      ) : (
        <div className="space-y-3">
          {visible.map((item) => (
            <article
              key={item.id}
              data-testid={`news-item-${item.id}`}
              className="rounded-2xl bg-neutral-950 border border-neutral-800 p-5 space-y-3"
            >
              <div className="flex items-center justify-between gap-2">
                <span className={`text-[10px] font-black uppercase tracking-wider px-2.5 py-0.5 rounded-full border ${tagColor(item.tag)}`}>
                  {item.tag || 'Update'}
                </span>
                {item.date && (
                  <span className="text-[11px] font-mono text-neutral-500">{item.date}</span>
                )}
              </div>

              <h2 className="text-lg font-black text-white tracking-tight leading-snug">
                {item.title}
              </h2>

              <p className="text-sm text-neutral-400 leading-relaxed">
                {item.summary}
              </p>

              {item.cta_to && (
                <Link
                  to={item.cta_to}
                  className="inline-flex items-center gap-1.5 text-xs font-black uppercase tracking-wider text-[#D2FF00] hover:underline pt-1"
                >
                  {item.cta_label || 'Check it out'} <ArrowUpRight size={14} />
                </Link>
              )}
            </article>
          ))}
        </div>
      )}
    </div>
  );
}