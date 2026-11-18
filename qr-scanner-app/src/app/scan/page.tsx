'use client';

/* eslint-disable @next/next/no-img-element -- Camera previews use local data and blob URLs. */

import React, { useState, useEffect, useRef, useSyncExternalStore } from 'react';
import { useRouter } from 'next/navigation';
import dynamic from 'next/dynamic';

// Import ScannerWrapper dynamically with SSR disabled
const ScannerWrapper = dynamic(() => import('@/components/ScannerWrapper'), {
  ssr: false,
  loading: () => (
    <div className="w-full aspect-[16/8] max-w-md mx-auto rounded-2xl bg-slate-100 border border-slate-200 flex items-center justify-center">
      <div className="text-slate-400 text-sm flex flex-col items-center gap-2">
        <svg className="animate-spin h-6 w-6 text-blue-500" fill="none" viewBox="0 0 24 24">
          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
        </svg>
        Initializing Camera...
      </div>
    </div>
  ),
});

interface ScannedHistoryItem {
  id: string;
  timestamp: string;
}

const subscribeToClient = () => () => {};
const clientSnapshot = () => true;
const serverSnapshot = () => false;
const errorMessage = (error: unknown) => error instanceof Error ? error.message : 'Unknown error';

function rememberHistory(items: ScannedHistoryItem[]) {
  try { sessionStorage.setItem('scan_history', JSON.stringify(items)); } catch { /* Storage may be disabled. */ }
}

function readSavedHistory(): ScannedHistoryItem[] {
  if (typeof window === 'undefined') return [];
  try {
    const parsed: unknown = JSON.parse(sessionStorage.getItem('scan_history') || '[]');
    return Array.isArray(parsed)
      ? parsed.filter(item => typeof item?.id === 'string' && typeof item?.timestamp === 'string').slice(0, 10)
      : [];
  } catch { return []; }
}

export default function ScanPage() {
  const router = useRouter();
  const mounted = useSyncExternalStore(subscribeToClient, clientSnapshot, serverSnapshot);
  const [activeTab, setActiveTab] = useState<'receiving' | 'shipping'>('receiving');
  const [receivingSubSection, setReceivingSubSection] = useState<'barcode' | 'document'>('barcode');
  const [shippingSubSection, setShippingSubSection] = useState<'barcode' | 'capture'>('barcode');
  
  const [scannedValue, setScannedValue] = useState('');
  const [manualValue, setManualValue] = useState('');
  const [submitting, setSubmitting] = useState(false);
  const submissionRef = useRef(false);
  const [message, setMessage] = useState<{ type: 'success' | 'error'; text: string } | null>(null);
  const [history, setHistory] = useState<ScannedHistoryItem[]>(readSavedHistory);

  // Shipping capture camera references & state
  const videoRef = useRef<HTMLVideoElement>(null);
  const shippingStreamRef = useRef<MediaStream | null>(null);
  const [stream, setStream] = useState<MediaStream | null>(null);
  const [cameraActive, setCameraActive] = useState(false);

  // Document scan camera references & state
  const docVideoRef = useRef<HTMLVideoElement>(null);
  const documentStreamRef = useRef<MediaStream | null>(null);
  const [docStream, setDocStream] = useState<MediaStream | null>(null);
  const [docCameraActive, setDocCameraActive] = useState(false);
  const [docPages, setDocPages] = useState<string[]>([]);

  useEffect(() => {
    // Access is enforced server-side by middleware; this is a fallback for a
    // session that expires while the page is open.
    fetch('/api/auth/session')
      .then((res) => res.json())
      .then((data) => {
        if (!data.authenticated) router.push('/login');
      })
      .catch(() => {});

  }, [router]);

  // Each effect owns its stream, including cameras that finish opening after
  // the user has already changed sections or left the page.
  useEffect(() => {
    if (!mounted) return;
    let cancelled = false;
    let ownedStream: MediaStream | null = null;
    const shipping = activeTab === 'shipping' && shippingSubSection === 'capture';
    const document = activeTab === 'receiving' && receivingSubSection === 'document';
    const timer = setTimeout(async () => {
      setCameraActive(false);
      setDocCameraActive(false);
      setStream(null);
      setDocStream(null);
      setMessage(null);
      if (!shipping && !document) return;
      try {
        if (!navigator.mediaDevices?.getUserMedia) throw new Error('Camera access requires a secure browser connection.');
        const opened = await navigator.mediaDevices.getUserMedia({ video: { facingMode: 'environment' } });
        if (cancelled) {
          opened.getTracks().forEach(track => track.stop());
          return;
        }
        ownedStream = opened;
        if (shipping) {
          shippingStreamRef.current = opened;
          setStream(opened);
          setCameraActive(true);
        } else {
          documentStreamRef.current = opened;
          setDocStream(opened);
          setDocCameraActive(true);
        }
      } catch (error: unknown) {
        if (!cancelled) setMessage({ type: 'error', text: `Could not open the camera: ${errorMessage(error)}` });
      }
    }, shipping || document ? 400 : 0);
    return () => {
      cancelled = true;
      clearTimeout(timer);
      ownedStream?.getTracks().forEach(track => track.stop());
      if (shippingStreamRef.current === ownedStream) shippingStreamRef.current = null;
      if (documentStreamRef.current === ownedStream) documentStreamRef.current = null;
    };
  }, [activeTab, receivingSubSection, shippingSubSection, mounted]);

  useEffect(() => {
    const video = videoRef.current;
    if (video && stream) {
      video.srcObject = stream;
      void video.play().catch(error => console.error('Camera playback failed:', error));
    }
  }, [stream]);

  useEffect(() => {
    const video = docVideoRef.current;
    if (video && docStream) {
      video.srcObject = docStream;
      void video.play().catch(error => console.error('Document camera playback failed:', error));
    }
  }, [docStream]);

  const stopCamera = () => {
    shippingStreamRef.current?.getTracks().forEach(track => track.stop());
    shippingStreamRef.current = null;
    setStream(null);
    setCameraActive(false);
  };

  const stopDocCamera = () => {
    documentStreamRef.current?.getTracks().forEach(track => track.stop());
    documentStreamRef.current = null;
    setDocStream(null);
    setDocCameraActive(false);
  };

  const handleScan = (value: string) => {
    if (value && value !== scannedValue) {
      setScannedValue(value);
      try {
        const AudioContextClass = window.AudioContext || (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
        if (!AudioContextClass) return;
        const audioCtx = new AudioContextClass();
        const oscillator = audioCtx.createOscillator();
        const gainNode = audioCtx.createGain();
        oscillator.connect(gainNode);
        gainNode.connect(audioCtx.destination);
        oscillator.type = 'sine';
        oscillator.frequency.setValueAtTime(1200, audioCtx.currentTime);
        gainNode.gain.setValueAtTime(0.1, audioCtx.currentTime);
        oscillator.start();
        oscillator.onended = () => { void audioCtx.close(); };
        oscillator.stop(audioCtx.currentTime + 0.1);
      } catch (err) {
        console.error('Audio beep failed', err);
      }
    }
  };

  const handleLogout = async () => {
    stopCamera();
    stopDocCamera();
    try {
      const response = await fetch('/api/auth/logout', { method: 'POST' });
      if (!response.ok) throw new Error('Sign-out failed.');
      setHistory([]);
      setDocPages([]);
      rememberHistory([]);
      router.push('/login');
      router.refresh();
    } catch {
      setMessage({ type: 'error', text: 'Could not sign out. Check your connection and try again.' });
    }
  };

  const readResponse = async (response: Response) => {
    if (response.status === 401) {
      router.replace('/login');
      throw new Error('Your session expired. Please sign in again.');
    }
    return response.json();
  };

  const handleSubmit = async (e?: React.FormEvent) => {
    if (e) e.preventDefault();
    
    const valueToSubmit = manualValue.trim() || scannedValue.trim();
    if (!valueToSubmit) return;

    if (submissionRef.current) return;
    submissionRef.current = true;
    setSubmitting(true);
    setMessage(null);

    try {
      const res = await fetch('/api/scan', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ trackingId: valueToSubmit }),
      });

      const data = await readResponse(res);

      if (res.ok && data.success) {
        setMessage({ type: 'success', text: `Captured: ${valueToSubmit}` });
        
        const newItem: ScannedHistoryItem = {
          id: valueToSubmit,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
        };
        const updatedHistory = [newItem, ...history].slice(0, 10);
        setHistory(updatedHistory);
        rememberHistory(updatedHistory);

        setScannedValue('');
        setManualValue('');
      } else {
        setMessage({ type: 'error', text: data.error || 'Failed to save scan' });
      }
    } catch (error: unknown) {
      setMessage({ type: 'error', text: errorMessage(error) });
    } finally {
      submissionRef.current = false;
      setSubmitting(false);
    }
  };

  const handleCaptureAndStore = async () => {
    const video = videoRef.current;
    if (!video || !cameraActive || !video.videoWidth || !video.videoHeight) {
      setMessage({ type: 'error', text: 'Camera not active' });
      return;
    }

    if (submissionRef.current) return;
    submissionRef.current = true;
    setSubmitting(true);
    setMessage(null);

    try {
      const canvas = document.createElement('canvas');
      const videoWidth = video.videoWidth;
      const videoHeight = video.videoHeight;
      const size = Math.min(videoWidth, videoHeight);
      
      canvas.width = Math.min(size, 1600);
      canvas.height = Math.min(size, 1600);
      const ctx = canvas.getContext('2d');
      
      if (!ctx) {
        throw new Error("Could not initialize 2D context");
      }

      const sx = (videoWidth - size) / 2;
      const sy = (videoHeight - size) / 2;
      ctx.drawImage(video, sx, sy, size, size, 0, 0, canvas.width, canvas.height);

      const dataUrl = canvas.toDataURL('image/jpeg', 0.85);

      const res = await fetch('/api/shipping-capture', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({ image: dataUrl }),
      });

      const data = await readResponse(res);

      if (res.ok && data.success) {
        setMessage({ type: 'success', text: 'Shipping photo captured and stored successfully!' });
        
        const newItem: ScannedHistoryItem = {
          id: `📷 Capture [${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}]`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
        };
        const updatedHistory = [newItem, ...history].slice(0, 10);
        setHistory(updatedHistory);
        rememberHistory(updatedHistory);
      } else {
        setMessage({ type: 'error', text: data.error || 'Failed to save shipping capture' });
      }
    } catch (err: unknown) {
      console.error(err);
      setMessage({ type: 'error', text: `Error capturing image: ${errorMessage(err)}` });
    } finally {
      submissionRef.current = false;
      setSubmitting(false);
    }
  };

  // Document Scan Handlers
  const handleAddPage = () => {
    const video = docVideoRef.current;
    if (!video || !docCameraActive || !video.videoWidth || !video.videoHeight) {
      setMessage({ type: 'error', text: 'Document camera feed not active' });
      return;
    }

    const canvas = document.createElement('canvas');
    const videoWidth = video.videoWidth;
    const videoHeight = video.videoHeight;

    let targetW = videoWidth;
    let targetH = Math.floor((videoWidth * 4) / 3);
    if (targetH > videoHeight) {
      targetH = videoHeight;
      targetW = Math.floor((videoHeight * 3) / 4);
    }

    const scale = Math.min(1, 1280 / Math.max(targetW, targetH));
    canvas.width = Math.round(targetW * scale);
    canvas.height = Math.round(targetH * scale);
    const ctx = canvas.getContext('2d');
    if (!ctx) {
      setMessage({ type: 'error', text: 'Canvas context initialization error' });
      return;
    }

    const sx = (videoWidth - targetW) / 2;
    const sy = (videoHeight - targetH) / 2;
    ctx.drawImage(video, sx, sy, targetW, targetH, 0, 0, canvas.width, canvas.height);

    const pageDataUrl = canvas.toDataURL('image/jpeg', 0.78);
    setDocPages(prev => [...prev, pageDataUrl]);
    setMessage({ type: 'success', text: `Page ${docPages.length + 1} added to current document!` });
  };

  const handleRemovePage = (index: number) => {
    setDocPages(prev => prev.filter((_, i) => i !== index));
  };

  const handleAddDocument = async () => {
    if (docPages.length === 0) {
      setMessage({ type: 'error', text: 'Please capture at least one page before adding document.' });
      return;
    }

    if (submissionRef.current) return;
    submissionRef.current = true;
    setSubmitting(true);
    setMessage(null);

    try {
      const { jsPDF } = await import('jspdf');
      const pdfDoc = new jsPDF({
        compress: true,
        orientation: 'portrait',
        unit: 'mm',
        format: 'a4',
      });

      const pdfWidth = pdfDoc.internal.pageSize.getWidth();
      const pdfHeight = pdfDoc.internal.pageSize.getHeight();

      for (let i = 0; i < docPages.length; i++) {
        if (i > 0) {
          pdfDoc.addPage();
        }
        const imageHeight = pdfWidth * 4 / 3;
        pdfDoc.addImage(docPages[i], 'JPEG', 0, (pdfHeight - imageHeight) / 2, pdfWidth, imageHeight);
      }

      const pdfDataUrl = 'data:application/pdf;base64,' + pdfDoc.output('datauristring').split(',')[1];

      const res = await fetch('/api/receiving-documents', {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
        },
        body: JSON.stringify({
          pdf: pdfDataUrl,
          pagesCount: docPages.length,
        }),
      });

      const data = await readResponse(res);

      if (res.ok && data.success) {
        setMessage({ type: 'success', text: `Document with ${docPages.length} page(s) compiled & saved successfully!` });
        
        const newItem: ScannedHistoryItem = {
          id: `📄 Document [${docPages.length} ${docPages.length === 1 ? 'page' : 'pages'} - ${new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}]`,
          timestamp: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
        };
        const updatedHistory = [newItem, ...history].slice(0, 10);
        setHistory(updatedHistory);
        rememberHistory(updatedHistory);
        
        setDocPages([]);
      } else {
        setMessage({ type: 'error', text: data.error || 'Failed to save receiving document' });
      }
    } catch (err: unknown) {
      console.error('Document compilation error:', err);
      setMessage({ type: 'error', text: `Error compiling document: ${errorMessage(err)}` });
    } finally {
      submissionRef.current = false;
      setSubmitting(false);
    }
  };

  if (!mounted) {
    return (
      <div className="min-h-screen bg-slate-50 flex items-center justify-center">
        <div className="text-slate-400 text-sm">Loading...</div>
      </div>
    );
  }

  const finalValue = manualValue.trim() || scannedValue.trim();

  const renderBarcodeScanner = () => (
    <div className="space-y-2">
      <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
        Camera Scanner
      </label>
      <ScannerWrapper onScan={handleScan}>
        {({ refreshScanner }) => (
          /* Input Form */
          <div className="space-y-4 bg-white border border-slate-200 p-5 rounded-2xl shadow-xl">
            {message && (
              <div
                className={`p-3 text-xs rounded-xl border text-center font-semibold ${
                  message.type === 'success'
                    ? 'bg-green-50 border-green-200 text-green-700'
                    : 'bg-red-50 border-red-200 text-red-700'
                }`}
              >
                {message.text}
              </div>
            )}

            <div className="space-y-1.5">
              <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
                Scanned / Tracking ID
              </label>
              <input
                type="text"
                value={manualValue || scannedValue}
                onChange={(e) => {
                  setManualValue(e.target.value);
                  setScannedValue('');
                }}
                placeholder="Scan code or enter manually..."
                className="w-full px-4 py-3 bg-slate-50 border border-slate-200 rounded-xl text-slate-900 placeholder-slate-400 focus:outline-none focus:ring-2 focus:ring-blue-500/20 focus:border-blue-500 transition-all text-sm font-mono"
              />
            </div>

            {/* Add Tracking ID Action Button */}
            <button
              type="button"
              disabled={!finalValue || submitting}
              onClick={() => handleSubmit()}
              className="w-full py-3.5 px-4 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-100 disabled:text-slate-400 disabled:cursor-not-allowed text-white font-bold rounded-xl text-sm transition-all shadow-lg shadow-blue-500/10 flex items-center justify-center gap-2 cursor-pointer"
            >
              {submitting ? (
                <>
                  <svg className="animate-spin -ml-1 mr-3 h-5 w-5 text-white" fill="none" viewBox="0 0 24 24">
                    <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                    <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                  </svg>
                  Saving Scan...
                </>
              ) : (
                'Add Tracking ID'
              )}
            </button>

            {/* Refresh Scanner Button */}
            <button
              type="button"
              disabled={!finalValue || submitting}
              onClick={() => {
                setScannedValue('');
                setManualValue('');
                refreshScanner();
              }}
              className="w-full py-3.5 px-4 bg-slate-200 hover:bg-slate-300 text-slate-800 font-bold rounded-xl text-sm transition-all flex items-center justify-center gap-2 cursor-pointer border border-slate-300/60 disabled:bg-slate-100 disabled:text-slate-400 disabled:opacity-75 disabled:border-slate-200/60 disabled:cursor-not-allowed shadow-sm"
            >
              <span>🔄</span> Refresh
            </button>
          </div>
        )}
      </ScannerWrapper>
    </div>
  );

  return (
    <div className="min-h-screen w-full flex flex-col bg-slate-50 text-slate-900 select-none relative overflow-x-hidden">
      {/* Header */}
      <header className="border-b border-slate-200 bg-white/80 backdrop-blur px-4 py-3 flex items-center justify-between shadow-sm">
        <div className="flex items-center gap-2">
          <span className="text-xl">📥</span>
          <span className="font-bold text-sm tracking-wide text-slate-700">RMS SCANNER</span>
        </div>
        <button
          onClick={handleLogout}
          className="text-xs font-semibold px-3 py-1.5 rounded-lg border border-slate-200 bg-white text-slate-500 hover:text-slate-900 hover:bg-slate-50 transition-colors cursor-pointer"
        >
          Sign Out
        </button>
      </header>

      {/* Tab Selector */}
      <div className="flex border-b border-slate-200 bg-white shadow-sm w-full">
        <button
          type="button"
          onClick={() => {
            setActiveTab('receiving');
            setMessage(null);
          }}
          className={`flex-1 py-3.5 text-center text-sm font-semibold transition-all border-b-2 cursor-pointer ${
            activeTab === 'receiving'
              ? 'border-blue-600 text-blue-600 bg-blue-50/10'
              : 'border-transparent text-slate-500 hover:text-slate-900'
          }`}
        >
          📥 Receiving Scan
        </button>
        <button
          type="button"
          onClick={() => {
            setActiveTab('shipping');
            setMessage(null);
          }}
          className={`flex-1 py-3.5 text-center text-sm font-semibold transition-all border-b-2 cursor-pointer ${
            activeTab === 'shipping'
              ? 'border-blue-600 text-blue-600 bg-blue-50/10'
              : 'border-transparent text-slate-500 hover:text-slate-900'
          }`}
        >
          🚢 Shipping Capture
        </button>
      </div>

      {/* Main Container */}
      <main className="flex-1 flex flex-col p-4 space-y-6 max-w-md mx-auto w-full pb-10">
        
        {/* Toggleable sections */}
        {activeTab === 'receiving' ? (
          <>
            {/* Sub-section Toggler for Receiving */}
            <div className="flex bg-slate-200/70 p-1 rounded-xl text-xs font-semibold shadow-inner">
              <button
                type="button"
                onClick={() => {
                  setReceivingSubSection('barcode');
                  setMessage(null);
                }}
                className={`flex-1 py-2.5 rounded-lg transition-all cursor-pointer flex items-center justify-center gap-1.5 ${
                  receivingSubSection === 'barcode'
                    ? 'bg-white text-blue-600 shadow-sm font-bold'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <span>📊</span> Scan BarCode
              </button>
              <button
                type="button"
                onClick={() => {
                  setReceivingSubSection('document');
                  setMessage(null);
                }}
                className={`flex-1 py-2.5 rounded-lg transition-all cursor-pointer flex items-center justify-center gap-1.5 ${
                  receivingSubSection === 'document'
                    ? 'bg-white text-blue-600 shadow-sm font-bold'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <span>📄</span> Scan Document
              </button>
            </div>

            {receivingSubSection === 'barcode' ? (
              renderBarcodeScanner()
            ) : (
              /* Document Scanner Section */
              <div className="space-y-4">
                <div className="space-y-2">
                  <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
                    Document Camera (Vertical Preview)
                  </label>
                  
                  <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-black aspect-[3/4] max-w-md mx-auto w-full flex items-center justify-center shadow-xl">
                    {docCameraActive ? (
                      <video
                        ref={docVideoRef}
                        autoPlay
                        playsInline
                        muted
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      <div className="text-slate-500 text-xs flex flex-col items-center gap-2">
                        <svg className="animate-spin h-6 w-6 text-blue-500" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                        </svg>
                        Starting Document Camera...
                      </div>
                    )}
                    {/* Document Framing Overlay */}
                    <div className="absolute inset-4 border-2 border-dashed border-white/40 rounded-xl pointer-events-none" />
                  </div>
                </div>

                {/* Document Controls Card */}
                <div className="space-y-4 bg-white border border-slate-200 p-5 rounded-2xl shadow-xl">
                  {message && (
                    <div
                      className={`p-3 text-xs rounded-xl border text-center font-semibold ${
                        message.type === 'success'
                          ? 'bg-green-50 border-green-200 text-green-700'
                          : 'bg-red-50 border-red-200 text-red-700'
                      }`}
                    >
                      {message.text}
                    </div>
                  )}

                  {/* Add Page Button */}
                  <button
                    type="button"
                    disabled={!docCameraActive || submitting}
                    onClick={handleAddPage}
                    className="w-full py-4 px-4 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-100 disabled:text-slate-400 disabled:cursor-not-allowed text-white font-bold rounded-xl text-sm transition-all shadow-lg shadow-blue-500/10 flex items-center justify-center gap-2 cursor-pointer"
                  >
                    <span className="text-base">📸</span> Add Page
                  </button>

                  {/* Captured Pages Previews Section */}
                  {docPages.length > 0 && (
                    <div className="space-y-3 pt-3 border-t border-slate-100">
                      <div className="flex items-center justify-between">
                        <span className="text-xs font-bold text-slate-700">
                          Captured Pages ({docPages.length})
                        </span>
                        <button
                          type="button"
                          onClick={() => setDocPages([])}
                          className="text-xs text-red-500 hover:text-red-700 font-semibold cursor-pointer"
                        >
                          Clear All
                        </button>
                      </div>

                      <div className="flex gap-2 overflow-x-auto pb-2 scrollbar-thin">
                        {docPages.map((pageImg, idx) => (
                          <div key={idx} className="relative flex-shrink-0 w-20 h-28 border border-slate-200 rounded-lg overflow-hidden bg-slate-100 group shadow-sm">
                            <img src={pageImg} alt={`Page ${idx + 1}`} className="w-full h-full object-cover" />
                            <span className="absolute bottom-1 left-1 bg-black/60 text-white text-[10px] font-mono px-1.5 py-0.5 rounded">
                              P{idx + 1}
                            </span>
                            <button
                              type="button"
                              onClick={() => handleRemovePage(idx)}
                              className="absolute top-1 right-1 bg-red-600 text-white rounded-full w-5 h-5 flex items-center justify-center text-xs font-bold shadow hover:bg-red-700 cursor-pointer"
                            >
                              &times;
                            </button>
                          </div>
                        ))}
                      </div>

                      {/* Add Document Button */}
                      <button
                        type="button"
                        disabled={submitting}
                        onClick={handleAddDocument}
                        className="w-full py-4 px-4 bg-green-600 hover:bg-green-500 disabled:bg-slate-100 disabled:text-slate-400 disabled:cursor-not-allowed text-white font-bold rounded-xl text-sm transition-all shadow-lg shadow-green-500/10 flex items-center justify-center gap-2 cursor-pointer"
                      >
                        {submitting ? (
                          <>
                            <svg className="animate-spin -ml-1 mr-3 h-5 w-5 text-white" fill="none" viewBox="0 0 24 24">
                              <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                              <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                            </svg>
                            Compiling & Saving PDF...
                          </>
                        ) : (
                          <>
                            <span className="text-base">📄</span> Add Document
                          </>
                        )}
                      </button>
                    </div>
                  )}
                </div>
              </div>
            )}
          </>
        ) : (
          <>
            {/* Sub-section Toggler for Shipping */}
            <div className="flex bg-slate-200/70 p-1 rounded-xl text-xs font-semibold shadow-inner">
              <button
                type="button"
                onClick={() => {
                  setShippingSubSection('barcode');
                  setMessage(null);
                }}
                className={`flex-1 py-2.5 rounded-lg transition-all cursor-pointer flex items-center justify-center gap-1.5 ${
                  shippingSubSection === 'barcode'
                    ? 'bg-white text-blue-600 shadow-sm font-bold'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <span>📊</span> Scan BarCode
              </button>
              <button
                type="button"
                onClick={() => {
                  setShippingSubSection('capture');
                  setMessage(null);
                }}
                className={`flex-1 py-2.5 rounded-lg transition-all cursor-pointer flex items-center justify-center gap-1.5 ${
                  shippingSubSection === 'capture'
                    ? 'bg-white text-blue-600 shadow-sm font-bold'
                    : 'text-slate-600 hover:text-slate-900'
                }`}
              >
                <span>📸</span> Capture Shipment
              </button>
            </div>

            {shippingSubSection === 'barcode' ? (
              renderBarcodeScanner()
            ) : (
              <>
                {/* Camera Viewport (Ratio 1:1) for Shipping Capture */}
                <div className="space-y-2">
                  <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
                    Shipping Photo Camera (1:1 Ratio)
                  </label>
                  
                  <div className="relative overflow-hidden rounded-2xl border border-slate-200 bg-black aspect-square max-w-md mx-auto w-full flex items-center justify-center shadow-xl">
                    {cameraActive ? (
                      <video
                        ref={videoRef}
                        autoPlay
                        playsInline
                        muted
                        className="w-full h-full object-cover"
                      />
                    ) : (
                      <div className="text-slate-500 text-xs flex flex-col items-center gap-2">
                        <svg className="animate-spin h-6 w-6 text-blue-500" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                        </svg>
                        Starting Camera Feed...
                      </div>
                    )}
                    {/* 1:1 framing grid overlay */}
                    <div className="absolute inset-0 border border-white/10 pointer-events-none" />
                    <div className="absolute inset-x-0 top-1/3 border-b border-white/5 pointer-events-none" />
                    <div className="absolute inset-x-0 top-2/3 border-b border-white/5 pointer-events-none" />
                    <div className="absolute inset-y-0 left-1/3 border-r border-white/5 pointer-events-none" />
                    <div className="absolute inset-y-0 left-2/3 border-r border-white/5 pointer-events-none" />
                  </div>
                </div>

                {/* Action Card */}
                <div className="space-y-4 bg-white border border-slate-200 p-5 rounded-2xl shadow-xl">
                  {message && (
                    <div
                      className={`p-3 text-xs rounded-xl border text-center font-semibold ${
                        message.type === 'success'
                          ? 'bg-green-50 border-green-200 text-green-700'
                          : 'bg-red-50 border-red-200 text-red-700'
                      }`}
                    >
                      {message.text}
                    </div>
                  )}

                  <button
                    type="button"
                    disabled={!cameraActive || submitting}
                    onClick={handleCaptureAndStore}
                    className="w-full py-4 px-4 bg-blue-600 hover:bg-blue-500 disabled:bg-slate-100 disabled:text-slate-400 disabled:cursor-not-allowed text-white font-bold rounded-xl text-sm transition-all shadow-lg shadow-blue-500/10 flex items-center justify-center gap-2 cursor-pointer"
                  >
                    {submitting ? (
                      <>
                        <svg className="animate-spin -ml-1 mr-3 h-5 w-5 text-white" fill="none" viewBox="0 0 24 24">
                          <circle className="opacity-25" cx="12" cy="12" r="10" stroke="currentColor" strokeWidth="4" />
                          <path className="opacity-75" fill="currentColor" d="M4 12a8 8 0 018-8V0C5.373 0 0 5.373 0 12h4zm2 5.291A7.962 7.962 0 014 12H0c0 3.042 1.135 5.824 3 7.938l3-2.647z" />
                        </svg>
                        Uploading Photo...
                      </>
                    ) : (
                      <>
                        <span className="text-base">📸</span> Capture and Store
                      </>
                    )}
                  </button>
                </div>
              </>
            )}
          </>
        )}

        {/* History (Shared) */}
        <div className="space-y-2 flex-1">
          <label className="text-xs font-semibold text-slate-500 uppercase tracking-wider block">
            Recent Scans & Captures (This Session)
          </label>
          <div className="border border-slate-200 rounded-2xl overflow-hidden bg-white shadow-sm max-h-[200px] overflow-y-auto">
            {history.length === 0 ? (
              <div className="p-8 text-center text-xs text-slate-400">
                No items scanned or captured in this session yet
              </div>
            ) : (
              <div className="divide-y divide-slate-100">
                {history.map((item, idx) => (
                  <div key={idx} className="flex justify-between items-center p-3 text-sm font-mono hover:bg-slate-50 transition-colors">
                    <span className="text-blue-600 truncate max-w-[220px]">{item.id}</span>
                    <span className="text-slate-400 text-xs">{item.timestamp}</span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </main>
    </div>
  );
}
