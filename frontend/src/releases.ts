export interface Release {
  version: string
  date: string
  label?: 'latest' | 'beta' | 'major'
  /** One sentence for the in-app "What's new" bar. Releases without one (small
   *  fix-ups) are listed on /changelog but don't bring the bar back. */
  summary?: string
  sections: {
    type: 'notice' | 'new' | 'improved' | 'fixed' | 'removed'
    items: string[]
  }[]
}

export const RELEASES: Release[] = [
  {
    version: '3.2.0',
    date: 'December 2026',
    label: 'latest',
    summary: 'Searches now need keywords, or a target job title saved in your Profile.',
    sections: [
      {
        type: 'notice',
        items: [
          'A search needs keywords, or a target job title saved on your Profile page. Before, an empty search used the top of your resume as the search term, which is usually your name and contact details, and sent it to LinkedIn and Adzuna.',
          'Scheduled searches follow the same rule. A schedule with no keywords now searches for your target job title, and is skipped (with a note in your activity log) if you haven\'t saved one.',
        ],
      },
      {
        type: 'new',
        items: [
          'Target job title on the Profile page. Leave the keywords box empty on the Search page to search for it.',
        ],
      },
    ],
  },
  {
    version: '3.1.3',
    date: 'December 2026',
    sections: [
      {
        type: 'fixed',
        items: [
          'The Board now shows up to 500 jobs. It used to stop at 100 without saying so.',
          'Changing a job\'s stage now updates the open job panel straight away.',
          'Opening or refreshing /docs now shows the Docs page instead of a technical API page.',
        ],
      },
      {
        type: 'improved',
        items: [
          'The Feed uses far less data. It no longer downloads every resume and job description every few seconds, and it checks for updates less often when nothing is running.',
        ],
      },
    ],
  },
  {
    version: '3.1.2',
    date: 'December 2026',
    sections: [
      {
        type: 'fixed',
        items: [
          'Busy days no longer end in "AI limit reached" errors after about 20 scored jobs. Scoring now spreads the work across several AI models and paces its requests, so it can score many more jobs per day.',
        ],
      },
    ],
  },
  {
    version: '3.1.1',
    date: 'December 2026',
    sections: [
      {
        type: 'fixed',
        items: [
          'Cover letters, resume suggestions and interview prep now read your whole resume. Before, they only saw the first part, usually your contact details and summary, and missed your work history.',
          'Adzuna returned no jobs at all for remote searches, and other Adzuna searches often ran out of time. Both are fixed.',
          'Downloading a cover letter as a PDF failed when the text contained characters like "<" or "&".',
          'Saved jobs now show their deadline and interview prep, like the main feed does.',
          'LinkedIn results now respect the "posted within" setting.',
        ],
      },
    ],
  },
  {
    version: '3.1.0',
    date: 'December 2026',
    summary: 'Searches now send one summary email, and cover letters are made only when you ask for one.',
    sections: [
      {
        type: 'notice',
        items: [
          'Searching, scheduling, cover letters and interview prep now need a verified email address. If you see the "verify your email" banner, use the resend link in it.',
          'New passwords must be at least 8 characters. Existing passwords keep working.',
          'A reset code stops working after 5 wrong attempts. Request a new one if that happens.',
        ],
      },
      {
        type: 'new',
        items: [
          'One summary email per search. When scoring finishes you get a single email listing every job at or above your match threshold, with the score, the reasons, missing skills and a link to the posting.',
          'Cover letters and resume suggestions are now made on demand. Open a job and press Generate Cover Letter to get both.',
        ],
      },
      {
        type: 'improved',
        items: [
          'Searches are faster and use far fewer AI calls, because jobs are only scored during a search.',
          'The "Auto Pipeline" switch on the Search and Settings pages is now called "Email summary". Turn it on to get the summary email after each search.',
          'Changing or resetting your password now signs you out on every other device.',
          'Rate limits now apply to each visitor separately, so someone else\'s failed logins can no longer lock you out.',
          'Security hardening across the app: emails are only ever sent to your own address, and old unused API endpoints were removed.',
        ],
      },
      {
        type: 'fixed',
        items: [
          'Regenerating a cover letter or interview prep showed the old text and said it was done. It now waits for the new version.',
          'A failed cover letter kept loading forever. It now shows an error, and gives up after 90 seconds.',
          'An invalid schedule time could stop scheduled searches from running. Times are now checked when you save them.',
          'Site announcements disappeared after each update.',
        ],
      },
    ],
  },
  {
    version: '3.0.0',
    date: 'April 2026',
    sections: [
      {
        type: 'new',
        items: [
          'Freemium tier system — Free (3 searches/day) and Premium (10 searches/day)',
          'Admin panel: tier toggle to upgrade/downgrade users between Free and Premium',
          'Usage counter on Search page showing searches used vs. daily limit',
          'Premium upgrade banner for free-tier users',
          'Tier badge (Free / Premium) visible on Profile page and Admin panel',
          'Onboarding flow on empty Feed — step-by-step guide for new users',
          'Privacy Policy page at /privacy covering data collection, storage, and your rights',
          'Support & FAQ page at /support with 10 common questions and contact cards',
          'Documentation page at /docs with pipeline guide, platform comparison, troubleshooting, and more',
          'Patch notes page at /changelog (this page)',
        ],
      },
      {
        type: 'fixed',
        items: [
          'Critical: cross-user data leak — User B could see User A\'s feed after a cache purge or deployment',
          'Tier upgrade not reflected in UI without a full page reload',
          'ConfigPage footer links pointing to broken targets (/api/docs and #)',
          'Cloudflare caching API responses by URL while ignoring auth cookies',
        ],
      },
      {
        type: 'improved',
        items: [
          'All API responses now include Cache-Control: no-store + Vary: Cookie headers to prevent Cloudflare caching user-specific data',
          'Auth store refreshes from /auth/me on every Search page mount to keep tier/usage data in sync',
          'Sidebar help icon links directly to /support',
        ],
      },
    ],
  },
  {
    version: '2.3.0',
    date: 'March 2026',
    sections: [
      {
        type: 'new',
        items: [
          'Resume A/B testing — upload multiple resumes and compare AI scores per job',
          'Auto-search scheduling — set a daily run time and keywords, pipeline runs automatically',
          'Analytics page with weekly activity chart, platform breakdown, and top scoring jobs',
          'Activity log — full history of searches, scoring events, and emails sent',
          'Admin panel: user list, job browser, system health check, activity feed',
        ],
      },
      {
        type: 'improved',
        items: [
          'Search results now stream via SSE — see jobs appear in real time instead of waiting for the full batch',
          'Pipeline runs scoring in parallel across all fetched jobs (faster throughput)',
          'Cover letter now references specific job requirements pulled from the description',
        ],
      },
    ],
  },
  {
    version: '2.2.0',
    date: 'February 2026',
    sections: [
      {
        type: 'new',
        items: [
          'Kanban board — drag-and-drop job pipeline across Discovered → Applied → Interview → Offer → Rejected',
          'Saved jobs — bookmark any job to review later, separate from the main feed',
          'Bulk actions in Feed: select multiple jobs and delete or re-queue in one click',
          'Feed filter pills — quickly filter by status (scored, emailed, error, below threshold)',
        ],
      },
      {
        type: 'improved',
        items: [
          'Job drawer redesigned with tabbed layout: Overview, Resume suggestions, Cover letter, Interview prep',
          'Match score now shown as a coloured ring (green ≥80, yellow ≥60, red <60)',
          'Missing skills list displayed as tags in the job drawer',
        ],
      },
    ],
  },
  {
    version: '2.1.0',
    date: 'January 2026',
    sections: [
      {
        type: 'new',
        items: [
          'Interview prep — AI-generated likely interview questions based on the job description and your resume',
          'Cover letter PDF download directly from the job drawer',
          'Retry button for jobs stuck in error state — re-queues them through the full pipeline',
          'Email notifications — receive a summary email when a high-match job is found',
        ],
      },
      {
        type: 'fixed',
        items: [
          'Pipeline would hang indefinitely on SMTP connection timeout — now fails fast with a clear error message',
          'PDF download using wrong argument order in generate_cover_letter_pdf()',
          'Jobs occasionally orphaned in "scoring" status after server restart — auto-reset to "error" on startup',
        ],
      },
    ],
  },
  {
    version: '2.0.0',
    date: 'December 2025',
    label: 'major',
    sections: [
      {
        type: 'new',
        items: [
          'Full frontend rewrite — React + TypeScript + Tailwind replacing the original single-file HTML app',
          'TanStack Query for server state, Zustand for auth — proper cache invalidation and optimistic updates',
          'Multi-resume management — upload PDF, DOCX, or TXT files and switch active resume at any time',
          'Forgot password / reset via 6-digit email code',
          'Email verification on registration',
          'Sidebar navigation replacing top-bar page switcher',
        ],
      },
      {
        type: 'improved',
        items: [
          'Auth now uses httpOnly cookie sessions instead of localStorage JWT tokens — more secure',
          'API responses validated with TypeScript interfaces end-to-end',
          'Dark-mode-only design system with consistent component library',
        ],
      },
    ],
  },
  {
    version: '1.2.0',
    date: 'November 2025',
    sections: [
      {
        type: 'new',
        items: [
          'Match threshold setting — only process jobs that score above your chosen percentage',
          'Below-threshold jobs are stored but skipped for tailoring/emailing to save AI credits',
          'Config page: adjust threshold, SMTP settings, and schedule from the UI',
        ],
      },
      {
        type: 'improved',
        items: [
          'Gemini API calls wrapped with exponential-backoff retry to handle rate limit bursts',
          'Score reasoning now stored per job and shown in the drawer',
        ],
      },
    ],
  },
  {
    version: '1.1.0',
    date: 'October 2025',
    sections: [
      {
        type: 'new',
        items: [
          'AI resume tailoring — Gemini rewrites your resume bullets to match each job description',
          'Cover letter generation — one-click cover letter personalised to the job and your background',
          'Multi-platform search: LinkedIn, Indeed, Glassdoor, ZipRecruiter, Google Jobs',
          'Dashboard stats: total jobs, emailed count, average match score, 7-day trend',
        ],
      },
    ],
  },
  {
    version: '1.0.0',
    date: 'September 2025',
    label: 'major',
    sections: [
      {
        type: 'new',
        items: [
          'Initial release — WorkfinderX (then named ResumeFlow AI)',
          'Job search via jobspy across Indeed and LinkedIn',
          'AI scoring with Google Gemini — match score 0–100% with reasoning and missing skills',
          'Automated pipeline: search → score → email notification',
          'User accounts with email/password auth',
          'Resume upload and storage',
        ],
      },
    ],
  },
]

/** Newest release that has a summary: the one the "What's new" bar announces. */
export const LATEST_RELEASE = RELEASES.find(r => r.summary) ?? RELEASES[0]

// Remembers, per browser, which announced release the user has already seen,
// so the "What's new" bar in Layout shows once per announced release.
const SEEN_RELEASE_KEY = 'wfx_seen_release'

export function hasSeenLatestRelease(): boolean {
  try {
    return localStorage.getItem(SEEN_RELEASE_KEY) === LATEST_RELEASE.version
  } catch {
    return true // storage blocked: don't nag on every page load
  }
}

export function markLatestReleaseSeen(): void {
  try {
    localStorage.setItem(SEEN_RELEASE_KEY, LATEST_RELEASE.version)
  } catch {
    // ignore
  }
}
