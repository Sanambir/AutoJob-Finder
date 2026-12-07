import { useEffect } from 'react'
import { useNavigate } from 'react-router-dom'
import { useAuthStore } from '../store/auth'
import { RELEASES, markLatestReleaseSeen } from '../releases'

const TYPE_META = {
  notice:   { label: 'Heads up', color: 'bg-violet-950/50 text-violet-300 border border-violet-700/30',     dot: 'bg-violet-400'  },
  new:      { label: 'New',      color: 'bg-emerald-950/50 text-emerald-400 border border-emerald-700/30',  dot: 'bg-emerald-500' },
  improved: { label: 'Improved', color: 'bg-blue-950/50 text-blue-400 border border-blue-700/30',           dot: 'bg-blue-400'    },
  fixed:    { label: 'Fixed',    color: 'bg-amber-950/50 text-amber-400 border border-amber-700/30',        dot: 'bg-amber-400'   },
  removed:  { label: 'Removed',  color: 'bg-red-950/50 text-red-400 border border-red-700/30',              dot: 'bg-red-400'     },
}

const LABEL_META = {
  latest: 'bg-white text-black',
  beta:   'bg-violet-950/60 text-violet-300 border border-violet-700/30',
  major:  'bg-white/10 text-white/70',
}

export default function ChangelogPage() {
  const navigate = useNavigate()
  const user = useAuthStore(s => s.user)

  useEffect(() => { markLatestReleaseSeen() }, [])

  return (
    <div className="min-h-screen bg-[#0e0e0e] text-white">
      {/* Nav */}
      <div className="max-w-3xl mx-auto px-6 py-6 flex items-center justify-between">
        <button
          onClick={() => navigate(user ? '/feed' : '/login')}
          className="flex items-center gap-2 text-white/40 hover:text-white text-sm transition-colors"
        >
          <span className="material-symbols-outlined" style={{ fontSize: 18 }}>arrow_back</span>
          {user ? 'Back to app' : 'Back to login'}
        </button>
        <span className="text-white/20 text-xs">WorkfinderX</span>
      </div>

      <div className="max-w-3xl mx-auto px-6 pb-24">
        <div className="mb-12">
          <h1 className="text-3xl font-black tracking-tight mb-3">Patch Notes</h1>
          <p className="text-white/40 text-sm">
            A record of every release — new features, improvements, and bug fixes.
          </p>
        </div>

        <div className="relative">
          {/* Timeline line */}
          <div className="absolute left-[7px] top-2 bottom-2 w-px bg-white/[0.06]" />

          <div className="space-y-12">
            {RELEASES.map((release) => (
              <div key={release.version} className="relative pl-8">
                {/* Timeline dot */}
                <div className="absolute left-0 top-[6px] w-3.5 h-3.5 rounded-full bg-[#0e0e0e] border-2 border-white/20 flex items-center justify-center">
                  <div className="w-1.5 h-1.5 rounded-full bg-white/40" />
                </div>

                {/* Version header */}
                <div className="flex items-center gap-3 mb-5">
                  <span className="text-lg font-black tracking-tight">v{release.version}</span>
                  {release.label && (
                    <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full ${LABEL_META[release.label]}`}>
                      {release.label}
                    </span>
                  )}
                  <span className="text-white/30 text-xs ml-auto">{release.date}</span>
                </div>

                {/* Sections */}
                <div className="space-y-4">
                  {release.sections.map((section) => {
                    const meta = TYPE_META[section.type]
                    return (
                      <div key={section.type} className="bg-[#1a1a1a] border border-white/[0.07] rounded-xl p-5">
                        <div className="flex items-center gap-2 mb-3">
                          <span className={`text-[10px] font-bold uppercase tracking-wider px-2 py-0.5 rounded-full ${meta.color}`}>
                            {meta.label}
                          </span>
                        </div>
                        <ul className="space-y-2">
                          {section.items.map((item, i) => (
                            <li key={i} className="flex gap-2.5 text-sm text-white/60">
                              <span className={`mt-[7px] w-1 h-1 rounded-full flex-shrink-0 ${meta.dot}`} />
                              <span>{item}</span>
                            </li>
                          ))}
                        </ul>
                      </div>
                    )
                  })}
                </div>
              </div>
            ))}
          </div>
        </div>

        {/* Footer */}
        <div className="mt-16 pt-6 border-t border-white/[0.06] flex items-center justify-between text-white/25 text-xs">
          <span>WorkfinderX · Open source</span>
          <a
            href="https://github.com/Sanambir/AutoJob-Finder"
            target="_blank"
            rel="noopener noreferrer"
            className="hover:text-white/60 transition-colors underline underline-offset-2"
          >
            View on GitHub →
          </a>
        </div>
      </div>
    </div>
  )
}
