/**
 * Middleware routes visitors to /scan or /login before this renders, so this
 * is only the brief loading state.
 */
export default function RootPage() {
  return (
    <div className="min-h-screen bg-slate-950 flex items-center justify-center">
      <div className="animate-pulse text-slate-400 text-sm">Loading RMS Scanner...</div>
    </div>
  );
}
