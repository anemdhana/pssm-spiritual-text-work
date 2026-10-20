import { useEffect, useMemo, useRef, useState } from 'react';

const QUALITY_OPTIONS = [
  'COMPACT_SIZE',
  'COMPACT_SIZE_SPEECH',
  'COMPACT_SIZE_MUSIC',
  'COMPACT_MUSIC_INSTRUMENTAL',
  'WHATSAPP',
  'MUSIC_CONCERT',
  'YOUTUBE_UPLOAD',
];

const API_BASE = '/api';
const INTERIM_COMMIT_DELAY_MS = 1200;

function extractVideoId(value) {
  const input = value.trim();
  const urlMatch = input.match(/(?:v=|youtu\.be\/)([A-Za-z0-9_-]{11})/);
  if (urlMatch) return urlMatch[1];
  return input;
}

function App() {
  const [activeView, setActiveView] = useState(() => {
    if (typeof window === 'undefined') {
      return 'download';
    }
    const params = new URLSearchParams(window.location.search);
    const requestedView = params.get('view');
    if (requestedView === 'transcribe') return 'transcribe';
    if (requestedView === 'cameraTranslate') return 'cameraTranslate';
    return 'download';
  });
  const [videoInput, setVideoInput] = useState('');
  const [quality, setQuality] = useState('COMPACT_SIZE_SPEECH');
  const [isRunning, setIsRunning] = useState(false);
  const [progress, setProgress] = useState(0);
  const [info, setInfo] = useState('Ready');
  const [error, setError] = useState('');
  const [logs, setLogs] = useState([]);

  const [isListening, setIsListening] = useState(false);
  const [transcriptText, setTranscriptText] = useState('');
  const [interimText, setInterimText] = useState('');
  const [transcriptionStatus, setTranscriptionStatus] = useState('Ready');
  const [transcriptionError, setTranscriptionError] = useState('');
  const [translatedTextByLanguage, setTranslatedTextByLanguage] = useState({});
  const [translationError, setTranslationError] = useState('');
  const [simpleTranscriptText, setSimpleTranscriptText] = useState('');
  const [simpleInterimText, setSimpleInterimText] = useState('');
  const [simpleTranscriptionStatus, setSimpleTranscriptionStatus] = useState('Ready');
  const [simpleTranscriptionError, setSimpleTranscriptionError] = useState('');
  const [isSimpleListening, setIsSimpleListening] = useState(false);
  const [selectedLanguage, setSelectedLanguage] = useState('en-US');
  const [selectedTranslationTargets, setSelectedTranslationTargets] = useState([]);
  const [pauseCommitMs, setPauseCommitMs] = useState(INTERIM_COMMIT_DELAY_MS);
  const recognitionRef = useRef(null);
  const shouldKeepListeningRef = useRef(false);
  const transcriptInterimTimerRef = useRef(null);
  const lastTranscriptCommittedRef = useRef('');
  const simpleRecognitionRef = useRef(null);
  const shouldKeepSimpleListeningRef = useRef(false);
  const simpleInterimTimerRef = useRef(null);

  const [cameraEnabled, setCameraEnabled] = useState(false);
  const [cameraError, setCameraError] = useState('');
  const [cameraSubtitle, setCameraSubtitle] = useState('');
  const [cameraInterimText, setCameraInterimText] = useState('');
  const [cameraStatus, setCameraStatus] = useState('Ready');
  const [cameraSourceLanguage, setCameraSourceLanguage] = useState('en-US');
  const [cameraTargetLanguage, setCameraTargetLanguage] = useState('');
  const [isCameraListening, setIsCameraListening] = useState(false);
  const [isVlcStreaming, setIsVlcStreaming] = useState(false);
  const [vlcStatus, setVlcStatus] = useState('Relay stopped');
  const [vlcError, setVlcError] = useState('');
  const [vlcUrl, setVlcUrl] = useState('udp://@127.0.0.1:1234');
  const cameraVideoRef = useRef(null);
  const cameraStreamRef = useRef(null);
  const cameraRecognitionRef = useRef(null);
  const shouldKeepCameraListeningRef = useRef(false);
  const cameraInterimTimerRef = useRef(null);
  const lastCameraCommittedRef = useRef('');
  const cameraStageRef = useRef(null);
  const vlcMediaRecorderRef = useRef(null);
  const vlcChunkQueueRef = useRef(Promise.resolve());

  const languageOptions = [
    { value: 'en-US', label: 'English' },
    { value: 'hi-IN', label: 'Hindi' },
    { value: 'te-IN', label: 'Telugu' },
    { value: 'ta-IN', label: 'Tamil' },
    { value: 'ml-IN', label: 'Malayalam' },
    { value: 'kn-IN', label: 'Kannada' },
  ];

  const translationOptions = [
    { value: 'en', label: 'English' },
    { value: 'hi', label: 'Hindi' },
    { value: 'te', label: 'Telugu' },
    { value: 'ta', label: 'Tamil' },
    { value: 'ml', label: 'Malayalam' },
    { value: 'kn', label: 'Kannada' },
  ];

  const canSubmit = useMemo(() => videoInput.trim().length > 0 && !isRunning, [videoInput, isRunning]);
  const selectedTranslationSummary = useMemo(() => {
    if (!selectedTranslationTargets.length) {
      return 'Off';
    }
    return selectedTranslationTargets
      .map((langCode) => translationOptions.find((option) => option.value === langCode)?.label || langCode)
      .join(', ');
  }, [selectedTranslationTargets]);
  const cameraSourceLabel = useMemo(
    () => languageOptions.find((option) => option.value === cameraSourceLanguage)?.label || 'English',
    [cameraSourceLanguage]
  );
  const cameraTargetLabel = useMemo(() => {
    if (!cameraTargetLanguage) {
      return 'Off';
    }
    return translationOptions.find((option) => option.value === cameraTargetLanguage)?.label || cameraTargetLanguage;
  }, [cameraTargetLanguage]);
  const isCameraOnlyMode = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('cameraOnly') === '1';
  const isTranscribeOnlyMode = typeof window !== 'undefined' && new URLSearchParams(window.location.search).get('transcribeOnly') === '1';

  function getSourceLanguageCode(locale) {
    return locale.split('-')[0]?.toLowerCase() || 'auto';
  }

  function toggleTranslationTarget(languageCode) {
    setSelectedTranslationTargets((prev) => {
      if (prev.includes(languageCode)) {
        return prev.filter((item) => item !== languageCode);
      }
      return [...prev, languageCode];
    });
  }

  function toggleCameraTargetLanguage(languageCode) {
    setCameraTargetLanguage((prev) => (prev === languageCode ? '' : languageCode));
  }

  function openTranscribeViewInNewTab() {
    if (typeof window === 'undefined') {
      return;
    }

    const url = new URL(window.location.href);
    url.searchParams.set('view', 'transcribe');
    url.searchParams.set('transcribeOnly', '1');
    url.searchParams.delete('cameraOnly');
    window.open(url.toString(), '_blank', 'noopener,noreferrer');
  }

  function openSimpleTranscribeViewInNewTab() {
    if (typeof window === 'undefined') {
      return;
    }

    const url = new URL(window.location.href);
    url.searchParams.set('view', 'transcribeSimple');
    url.searchParams.set('transcribeOnly', '1');
    url.searchParams.delete('cameraOnly');
    window.open(url.toString(), '_blank', 'noopener,noreferrer');
  }

  function openCameraViewInNewTab() {
    if (typeof window === 'undefined') {
      return;
    }

    const url = new URL(window.location.href);
    url.searchParams.set('view', 'cameraTranslate');
    url.searchParams.set('cameraOnly', '1');
    url.searchParams.delete('transcribeOnly');
    window.open(url.toString(), '_blank', 'noopener,noreferrer');
  }

  async function toggleCameraFullscreen() {
    if (typeof document === 'undefined') {
      return;
    }

    const stage = cameraStageRef.current;
    if (!stage) {
      return;
    }

    if (document.fullscreenElement) {
      await document.exitFullscreen();
      return;
    }

    if (stage.requestFullscreen) {
      await stage.requestFullscreen();
    }
  }

  useEffect(() => {
    return () => {
      shouldKeepListeningRef.current = false;
      shouldKeepCameraListeningRef.current = false;
      shouldKeepSimpleListeningRef.current = false;
      if (transcriptInterimTimerRef.current) {
        window.clearTimeout(transcriptInterimTimerRef.current);
        transcriptInterimTimerRef.current = null;
      }
      if (cameraInterimTimerRef.current) {
        window.clearTimeout(cameraInterimTimerRef.current);
        cameraInterimTimerRef.current = null;
      }
      if (simpleInterimTimerRef.current) {
        window.clearTimeout(simpleInterimTimerRef.current);
        simpleInterimTimerRef.current = null;
      }
      recognitionRef.current?.stop();
      simpleRecognitionRef.current?.stop();
      cameraRecognitionRef.current?.stop();
      cameraStreamRef.current?.getTracks().forEach((track) => track.stop());
      vlcMediaRecorderRef.current?.stop();
    };
  }, []);

  useEffect(() => {
    if (activeView === 'cameraTranslate') {
      return;
    }

    shouldKeepCameraListeningRef.current = false;
    cameraRecognitionRef.current?.stop();
    cameraRecognitionRef.current = null;
    setIsCameraListening(false);
    if (vlcMediaRecorderRef.current) {
      vlcMediaRecorderRef.current.stop();
      vlcMediaRecorderRef.current = null;
    }
    setIsVlcStreaming(false);
    void fetch(`${API_BASE}/vlc-stream/stop`, { method: 'POST' }).catch(() => {});
    if (cameraStreamRef.current) {
      cameraStreamRef.current.getTracks().forEach((track) => track.stop());
      cameraStreamRef.current = null;
    }
    setCameraEnabled(false);
  }, [activeView]);

  async function handleStart(event) {
    event.preventDefault();

    const videoId = extractVideoId(videoInput);
    if (!videoId || videoId.length < 11) {
      setError('Enter a valid YouTube Video ID or URL.');
      return;
    }

    setIsRunning(true);
    setProgress(0);
    setInfo('Starting download...');
    setError('');
    setLogs([]);

    try {
      const query = new URLSearchParams({
        video_id: videoId,
        quality,
        output_format: 'm4a',
      });

      const response = await fetch(`${API_BASE}/download-audio/stream?${query.toString()}`);
      if (!response.ok) {
        const payload = await response.json().catch(() => ({}));
        throw new Error(payload.error || 'Failed to start download process.');
      }

      if (!response.body) {
        throw new Error('Streaming not supported by browser response.');
      }

      const reader = response.body.getReader();
      const decoder = new TextDecoder();
      let buffer = '';

      while (true) {
        const { done, value } = await reader.read();
        if (done) break;

        buffer += decoder.decode(value, { stream: true });
        const events = buffer.split('\n\n');
        buffer = events.pop() || '';

        for (const eventChunk of events) {
          const dataLine = eventChunk
            .split('\n')
            .find((line) => line.startsWith('data: '));

          if (!dataLine) continue;

          const payload = JSON.parse(dataLine.slice(6));
          setLogs((prev) => [...prev, payload.message]);

          if (typeof payload.progress === 'number') {
            setProgress((prev) => Math.max(prev, payload.progress));
          }

          if (payload.type === 'error' || payload.type === 'failed') {
            setError(payload.message);
          } else {
            setInfo(payload.message);
          }
        }
      }
    } catch (err) {
      setError(err.message || 'Unexpected error while downloading audio.');
      setInfo('Failed');
    } finally {
      setIsRunning(false);
    }
  }

  async function requestTranslations(text, sourceLanguage, targetLanguages) {
    if (!text?.trim()) return;
    if (!targetLanguages.length) return;

    const params = new URLSearchParams({
      text,
      source_language: sourceLanguage,
      target_languages: targetLanguages.join(','),
    });

    try {
      const response = await fetch(`${API_BASE}/translate-text?${params.toString()}`);
      const payload = await response.json().catch(() => ({}));

      if (!response.ok) {
        throw new Error(payload.error || 'Translation request failed.');
      }

      return payload.translations || {};
    } catch (err) {
      throw new Error(err.message || 'Translation failed.');
    }
  }

  async function translateTextChunk(text, sourceLanguage, targetLanguages) {
    if (!text?.trim()) return;

    try {
      const translatedMap = await requestTranslations(text, sourceLanguage, targetLanguages);

      setTranslatedTextByLanguage((prev) => {
        const next = { ...prev };
        targetLanguages.forEach((lang) => {
          const translated = translatedMap[lang]?.trim();
          if (!translated) {
            return;
          }
          const existingText = next[lang] || '';
          next[lang] = !existingText
            ? `${translated}\n`
            : `${existingText}${existingText.endsWith('\n') ? '' : '\n'}${translated}\n`;
        });
        return next;
      });
      setTranslationError('');
    } catch (err) {
      setTranslationError(err.message);
    }
  }

  function commitTranscriptChunk(text) {
    const cleaned = text.trim();
    if (!cleaned) return;
    if (cleaned === lastTranscriptCommittedRef.current) return;

    lastTranscriptCommittedRef.current = cleaned;
    setInterimText('');
    setTranscriptText((prev) => {
      if (!prev) return `${cleaned}\n`;
      return `${prev}${prev.endsWith('\n') ? '' : '\n'}${cleaned}\n`;
    });
    void translateTextChunk(cleaned, getSourceLanguageCode(selectedLanguage), selectedTranslationTargets);
    setTranscriptionStatus('Captured live transcript');
  }

  function commitCameraSubtitle(text) {
    const cleaned = text.trim();
    if (!cleaned) return;
    if (cleaned === lastCameraCommittedRef.current) return;

    lastCameraCommittedRef.current = cleaned;
    setCameraInterimText('');

    if (!cameraTargetLanguage) {
      setCameraSubtitle(cleaned);
      setCameraStatus('Subtitle updated (source language)');
      setCameraError('');
      return;
    }

    setCameraStatus('Translating subtitle...');
    void (async () => {
      try {
        const translatedMap = await requestTranslations(
          cleaned,
          getSourceLanguageCode(cameraSourceLanguage),
          [cameraTargetLanguage]
        );
        const translated = translatedMap[cameraTargetLanguage]?.trim();
        if (translated) {
          setCameraSubtitle(translated);
          setCameraStatus('Subtitle updated');
          setCameraError('');
          return;
        }

        setCameraSubtitle('');
        setCameraStatus('Translation unavailable');
        setCameraError(`No translated text returned for ${cameraTargetLabel}.`);
      } catch (err) {
        setCameraSubtitle('');
        setCameraError(err.message || 'Live subtitle translation failed.');
        setCameraStatus('Subtitle translation failed');
      }
    })();
  }

  function startListening() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setTranscriptionError('Speech recognition is not available in this browser. Try Chrome or Edge.');
      return;
    }

    if (recognitionRef.current) {
      recognitionRef.current.stop();
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = selectedLanguage;
    shouldKeepListeningRef.current = true;

    recognition.onresult = (event) => {
      let interimSpeech = '';
      let finalSpeech = '';

      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const text = result[0].transcript.trim();

        if (result.isFinal) {
          finalSpeech += `${text} `;
        } else {
          interimSpeech += `${text} `;
        }
      }

      if (interimSpeech.trim()) {
        setInterimText(interimSpeech.trim());
        if (transcriptInterimTimerRef.current) {
          window.clearTimeout(transcriptInterimTimerRef.current);
        }
        transcriptInterimTimerRef.current = window.setTimeout(() => {
          commitTranscriptChunk(interimSpeech);
          transcriptInterimTimerRef.current = null;
        }, pauseCommitMs);
      } else {
        setInterimText('');
      }

      if (finalSpeech.trim()) {
        if (transcriptInterimTimerRef.current) {
          window.clearTimeout(transcriptInterimTimerRef.current);
          transcriptInterimTimerRef.current = null;
        }
        commitTranscriptChunk(finalSpeech);
      }
    };

    recognition.onerror = (event) => {
      if (event.error === 'no-speech') {
        setTranscriptionStatus('Listening... no speech detected yet');
        return;
      }
      setTranscriptionError(`Speech error: ${event.error}`);
      shouldKeepListeningRef.current = false;
      setIsListening(false);
      setTranscriptionStatus('Listening stopped');
    };

    recognition.onend = () => {
      recognitionRef.current = null;
      if (shouldKeepListeningRef.current) {
        window.setTimeout(() => {
          if (shouldKeepListeningRef.current && !recognitionRef.current) {
            startListening();
          }
        }, 120);
        return;
      }
      setIsListening(false);
      setTranscriptionStatus('Listening ended');
    };

    recognition.start();
    recognitionRef.current = recognition;
    setIsListening(true);
    setTranscriptionError('');
    setTranscriptionStatus('Listening for speech...');
  }

  function stopListening() {
    shouldKeepListeningRef.current = false;
    if (transcriptInterimTimerRef.current) {
      window.clearTimeout(transcriptInterimTimerRef.current);
      transcriptInterimTimerRef.current = null;
    }
    recognitionRef.current?.stop();
    recognitionRef.current = null;
    setIsListening(false);
    setInterimText('');
    setTranscriptionStatus('Stopped');
  }

  function clearTranscript() {
    lastTranscriptCommittedRef.current = '';
    if (transcriptInterimTimerRef.current) {
      window.clearTimeout(transcriptInterimTimerRef.current);
      transcriptInterimTimerRef.current = null;
    }
    setTranscriptText('');
    setTranslatedTextByLanguage({});
    setInterimText('');
    setTranscriptionError('');
    setTranslationError('');
    setTranscriptionStatus('Ready');
  }

  function clearSimpleTranscript() {
    if (simpleInterimTimerRef.current) {
      window.clearTimeout(simpleInterimTimerRef.current);
      simpleInterimTimerRef.current = null;
    }
    setSimpleTranscriptText('');
    setSimpleInterimText('');
    setSimpleTranscriptionError('');
    setSimpleTranscriptionStatus('Ready');
  }

  function startSimpleListening() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setSimpleTranscriptionError('Speech recognition is not available in this browser. Try Chrome or Edge.');
      return;
    }

    if (simpleRecognitionRef.current) {
      simpleRecognitionRef.current.stop();
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = selectedLanguage;
    shouldKeepSimpleListeningRef.current = true;

    recognition.onresult = (event) => {
      let interimSpeech = '';
      let finalSpeech = '';

      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const text = result[0].transcript.trim();

        if (result.isFinal) {
          finalSpeech += `${text} `;
        } else {
          interimSpeech += `${text} `;
        }
      }

      if (interimSpeech.trim()) {
        setSimpleInterimText(interimSpeech.trim());
      } else {
        setSimpleInterimText('');
      }

      if (finalSpeech.trim()) {
        const finalText = finalSpeech.trim();
        setSimpleTranscriptText((prev) => (prev ? `${prev}\n${finalText}` : finalText));
        setSimpleInterimText('');
      }
    };

    recognition.onerror = (event) => {
      if (event.error === 'no-speech') {
        setSimpleTranscriptionStatus('Listening... no speech detected yet');
        return;
      }
      setSimpleTranscriptionError(`Speech error: ${event.error}`);
      shouldKeepSimpleListeningRef.current = false;
      setIsSimpleListening(false);
      setSimpleTranscriptionStatus('Listening stopped');
    };

    recognition.onend = () => {
      simpleRecognitionRef.current = null;
      if (shouldKeepSimpleListeningRef.current) {
        window.setTimeout(() => {
          if (shouldKeepSimpleListeningRef.current && !simpleRecognitionRef.current) {
            startSimpleListening();
          }
        }, 120);
        return;
      }
      setIsSimpleListening(false);
      setSimpleTranscriptionStatus('Listening ended');
    };

    recognition.start();
    simpleRecognitionRef.current = recognition;
    setIsSimpleListening(true);
    setSimpleTranscriptionError('');
    setSimpleTranscriptionStatus('Listening for speech...');
  }

  function stopSimpleListening() {
    shouldKeepSimpleListeningRef.current = false;
    if (simpleInterimTimerRef.current) {
      window.clearTimeout(simpleInterimTimerRef.current);
      simpleInterimTimerRef.current = null;
    }
    simpleRecognitionRef.current?.stop();
    simpleRecognitionRef.current = null;
    setIsSimpleListening(false);
    setSimpleInterimText('');
    setSimpleTranscriptionStatus('Stopped');
  }

  async function startCamera() {
    try {
      if (cameraStreamRef.current) {
        return true;
      }
      const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
      cameraStreamRef.current = stream;
      if (cameraVideoRef.current) {
        cameraVideoRef.current.srcObject = stream;
      }
      setCameraEnabled(true);
      setCameraError('');
      setCameraStatus('Camera ready');
      return true;
    } catch (err) {
      setCameraError(err.message || 'Could not access camera.');
      setCameraStatus('Camera failed');
      return false;
    }
  }

  function stopCamera() {
    void stopVlcStream();
    if (cameraStreamRef.current) {
      cameraStreamRef.current.getTracks().forEach((track) => track.stop());
      cameraStreamRef.current = null;
    }
    if (cameraVideoRef.current) {
      cameraVideoRef.current.srcObject = null;
    }
    setCameraEnabled(false);
  }

  function stopCameraListening() {
    shouldKeepCameraListeningRef.current = false;
    if (cameraInterimTimerRef.current) {
      window.clearTimeout(cameraInterimTimerRef.current);
      cameraInterimTimerRef.current = null;
    }
    cameraRecognitionRef.current?.stop();
    cameraRecognitionRef.current = null;
    setIsCameraListening(false);
    setCameraInterimText('');
    setCameraStatus('Subtitle listening stopped');
  }

  async function startVlcStream() {
    try {
      setVlcError('');
      setVlcStatus('Starting relay...');

      if (!cameraStreamRef.current) {
        const cameraStarted = await startCamera();
        if (!cameraStarted || !cameraStreamRef.current) {
          throw new Error('Camera is required before starting VLC relay.');
        }
      }

      const relayResponse = await fetch(`${API_BASE}/vlc-stream/start`, { method: 'POST' });
      const relayPayload = await relayResponse.json().catch(() => ({}));
      if (!relayResponse.ok) {
        throw new Error(relayPayload.error || 'Could not start VLC relay.');
      }

      setVlcUrl(relayPayload.vlcUrl || 'udp://@127.0.0.1:1234');
      setVlcStatus('Preparing relay stream...');
      vlcChunkQueueRef.current = Promise.resolve();

      const stream = cameraStreamRef.current;
      if (!stream) {
        throw new Error('Camera stream is not available for relay.');
      }

      let recorder;
      try {
        recorder = new MediaRecorder(stream, { mimeType: 'video/webm;codecs=vp8,opus' });
      } catch (error) {
        recorder = new MediaRecorder(stream);
      }

      recorder.ondataavailable = (event) => {
        if (!event.data || event.data.size === 0) {
          return;
        }

        vlcChunkQueueRef.current = vlcChunkQueueRef.current
          .then(async () => {
            const buffer = await event.data.arrayBuffer();
            const response = await fetch(`${API_BASE}/vlc-stream/chunk`, {
              method: 'POST',
              headers: {
                'Content-Type': 'application/octet-stream',
              },
              body: buffer,
            });

            if (!response.ok) {
              const payload = await response.json().catch(() => ({}));
              throw new Error(payload.error || 'Failed to upload relay chunk.');
            }
          })
          .catch((err) => {
            setVlcError(err.message || 'Media relay upload failed.');
            setVlcStatus('Relay failed');
          });
      };

      recorder.onerror = () => {
        setVlcError('MediaRecorder error while sending stream to relay.');
        setVlcStatus('Relay failed');
      };

      recorder.start(500);
      vlcMediaRecorderRef.current = recorder;
      setIsVlcStreaming(true);
      setVlcStatus('Relay streaming. Open VLC Network Stream URL shown below.');
      setVlcError('');
    } catch (err) {
      setVlcError(err.message || 'Failed to start VLC streaming.');
      setVlcStatus('Relay failed');
      setIsVlcStreaming(false);
    }
  }

  async function stopVlcStream() {
    if (vlcMediaRecorderRef.current) {
      vlcMediaRecorderRef.current.stop();
      vlcMediaRecorderRef.current = null;
    }

    try {
      await fetch(`${API_BASE}/vlc-stream/stop`, { method: 'POST' });
    } catch (err) {
      // Ignore best-effort stop failures.
    }

    setIsVlcStreaming(false);
    setVlcStatus('Relay stopped');
  }

  function startCameraListening() {
    const SpeechRecognition = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SpeechRecognition) {
      setCameraError('Speech recognition is not available in this browser. Try Chrome or Edge.');
      return;
    }

    if (cameraRecognitionRef.current) {
      cameraRecognitionRef.current.stop();
    }

    const recognition = new SpeechRecognition();
    recognition.continuous = true;
    recognition.interimResults = true;
    recognition.lang = cameraSourceLanguage;
    shouldKeepCameraListeningRef.current = true;

    recognition.onresult = (event) => {
      let interimSpeech = '';
      let finalSpeech = '';

      for (let index = event.resultIndex; index < event.results.length; index += 1) {
        const result = event.results[index];
        const text = result[0].transcript.trim();

        if (result.isFinal) {
          finalSpeech += `${text} `;
        } else {
          interimSpeech += `${text} `;
        }
      }

      setCameraInterimText(interimSpeech.trim());
      if (interimSpeech.trim()) {
        if (cameraInterimTimerRef.current) {
          window.clearTimeout(cameraInterimTimerRef.current);
        }
        cameraInterimTimerRef.current = window.setTimeout(() => {
          commitCameraSubtitle(interimSpeech);
          cameraInterimTimerRef.current = null;
        }, pauseCommitMs);
      }

      if (finalSpeech.trim()) {
        if (cameraInterimTimerRef.current) {
          window.clearTimeout(cameraInterimTimerRef.current);
          cameraInterimTimerRef.current = null;
        }
        commitCameraSubtitle(finalSpeech);
      }
    };

    recognition.onerror = (event) => {
      if (event.error === 'no-speech') {
        setCameraStatus('Listening... no speech detected yet');
        return;
      }
      setCameraError(`Speech error: ${event.error}`);
      shouldKeepCameraListeningRef.current = false;
      setIsCameraListening(false);
      setCameraStatus('Subtitle listening failed');
    };

    recognition.onend = () => {
      cameraRecognitionRef.current = null;
      if (shouldKeepCameraListeningRef.current) {
        window.setTimeout(() => {
          if (shouldKeepCameraListeningRef.current && !cameraRecognitionRef.current) {
            startCameraListening();
          }
        }, 120);
        return;
      }
      setIsCameraListening(false);
      setCameraStatus('Subtitle listening ended');
    };

    recognition.start();
    cameraRecognitionRef.current = recognition;
    setIsCameraListening(true);
    setCameraError('');
    setCameraStatus('Listening for subtitle speech...');
  }

  useEffect(() => {
    if (!isVlcStreaming || !cameraSubtitle.trim()) {
      return;
    }

    const syncSubtitle = async () => {
      try {
        await fetch(`${API_BASE}/vlc-stream/subtitle`, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: cameraSubtitle }),
        });
      } catch (error) {
        setVlcError('Could not sync subtitle text to VLC relay.');
      }
    };

    void syncSubtitle();
  }, [cameraSubtitle, isVlcStreaming]);

  useEffect(() => {
    lastCameraCommittedRef.current = '';
    setCameraInterimText('');
    setCameraSubtitle('');
  }, [cameraSourceLanguage, cameraTargetLanguage]);

  return (
    <div className={`app-shell ${isCameraOnlyMode ? 'camera-only-mode' : ''}`}>
      <div className="main-area">
        <header className="top-bar">
          <div className="top-bar-primary">
            <div className="brand">PSSM</div>
            <nav className="nav-row">
              <button
                className={`nav-item ${activeView === 'download' ? 'active' : ''}`}
                type="button"
                onClick={() => setActiveView('download')}
              >
                Download Audio
              </button>
              <button
                className={`nav-item ${activeView === 'transcribe' ? 'active' : ''}`}
                type="button"
                onClick={() => setActiveView('transcribe')}
              >
                Live Transcribe
              </button>
              <button
                className={`nav-item ${activeView === 'transcribeSimple' ? 'active' : ''}`}
                type="button"
                onClick={() => setActiveView('transcribeSimple')}
              >
                Simple Live
              </button>
              <button
                className={`nav-item ${activeView === 'cameraTranslate' ? 'active' : ''}`}
                type="button"
                onClick={() => setActiveView('cameraTranslate')}
              >
                Camera Subtitles
              </button>
            </nav>
          </div>

          {activeView === 'transcribe' ? (
            <div className="top-bar-meta" aria-label="Live transcribe settings">
              <span className="meta-pill">
                <strong>Speech:</strong> {languageOptions.find((option) => option.value === selectedLanguage)?.label || 'English'}
              </span>
              <span className="meta-pill">
                <strong>Translate:</strong> {selectedTranslationSummary}
              </span>
              <button type="button" className="secondary-button" onClick={openSimpleTranscribeViewInNewTab}>
                Simple Page
              </button>
              <label htmlFor="pause-commit-ms" className="meta-slider-label">
                <span>Pause {(pauseCommitMs / 1000).toFixed(1)}s</span>
                <input
                  id="pause-commit-ms"
                  className="meta-slider"
                  type="range"
                  min="300"
                  max="2500"
                  step="100"
                  value={pauseCommitMs}
                  onChange={(event) => setPauseCommitMs(Number(event.target.value))}
                />
              </label>
            </div>
          ) : null}

          {activeView === 'cameraTranslate' ? (
            <div className="top-bar-meta" aria-label="Camera subtitle settings">
              <span className="meta-pill">
                <strong>Source:</strong> {cameraSourceLabel}
              </span>
              <span className="meta-pill">
                <strong>Subtitle:</strong> {cameraTargetLabel}
              </span>
              <span className="meta-pill">
                <strong>Relay:</strong> {isVlcStreaming ? 'Running' : 'Stopped'}
              </span>
              <button type="button" className="secondary-button" onClick={openSimpleTranscribeViewInNewTab}>
                Simple Page
              </button>
              <label htmlFor="camera-pause-commit-ms" className="meta-slider-label">
                <span>Pause {(pauseCommitMs / 1000).toFixed(1)}s</span>
                <input
                  id="camera-pause-commit-ms"
                  className="meta-slider"
                  type="range"
                  min="300"
                  max="2500"
                  step="100"
                  value={pauseCommitMs}
                  onChange={(event) => setPauseCommitMs(Number(event.target.value))}
                />
              </label>
            </div>
          ) : null}
        </header>

        <main className="content">
          {activeView === 'download' ? (
            <section className="panel">
              <h2>YouTube Audio Download</h2>
              <p>Download audio from a video ID using the existing Python workflow script.</p>

              <form onSubmit={handleStart} className="form-grid">
                <label htmlFor="videoId">Video ID or YouTube URL</label>
                <input
                  id="videoId"
                  value={videoInput}
                  onChange={(e) => setVideoInput(e.target.value)}
                  placeholder="e.g. Py8Z7D15JYo"
                />

                <label htmlFor="quality">Quality</label>
                <select id="quality" value={quality} onChange={(e) => setQuality(e.target.value)}>
                  {QUALITY_OPTIONS.map((option) => (
                    <option key={option} value={option}>
                      {option}
                    </option>
                  ))}
                </select>

                <button type="submit" disabled={!canSubmit}>
                  {isRunning ? 'Running...' : 'Download Audio'}
                </button>
              </form>

              <div className="progress-wrap" aria-live="polite">
                <div className="progress-label">Progress: {progress}%</div>
                <div className="progress-track">
                  <div className="progress-fill" style={{ width: `${progress}%` }} />
                </div>
              </div>

              <div className="status-box">
                <strong>Info:</strong> {info}
              </div>

              {error ? (
                <div className="error-box">
                  <strong>Error:</strong> {error}
                </div>
              ) : null}

              <div className="log-box">
                {logs.length === 0 ? <div className="log-line muted">Logs will appear here.</div> : null}
                {logs.map((line, idx) => (
                  <div key={`${line}-${idx}`} className="log-line">
                    {line}
                  </div>
                ))}
              </div>
            </section>
          ) : activeView === 'transcribe' ? (
            <section className="panel">
              <div className="toolbar-row">
                <div className="toolbar-actions">
                  <button
                    type="button"
                    className={`mic-button ${isListening ? 'listening' : ''}`}
                    onClick={isListening ? stopListening : startListening}
                  >
                    {isListening ? '⏹ Stop listening' : '🎤 Start listening'}
                  </button>
                  <button type="button" className="secondary-button" onClick={clearTranscript}>
                    Clear
                  </button>
                </div>
                <div className="language-buttons" role="group" aria-label="Select speaking language">
                  {languageOptions.map((option) => (
                    <button
                      key={option.value}
                      type="button"
                      className={`language-button ${selectedLanguage === option.value ? 'active' : ''}`}
                      onClick={() => setSelectedLanguage(option.value)}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="transcription-layout">
                <div className="transcription-left">
                  <h3>Live transcript</h3>
                  <div className="status-box">
                    <strong>Status:</strong> {transcriptionStatus}
                  </div>

                  {transcriptionError ? (
                    <div className="error-box">
                      <strong>Error:</strong> {transcriptionError}
                    </div>
                  ) : null}

                  {interimText ? (
                    <div className="interim-box">
                      <strong>Live preview:</strong> {interimText}
                    </div>
                  ) : null}

                  <div className="translation-toolbar">
                    <span className="translation-label">Translate to</span>
                    <div className="language-buttons" role="group" aria-label="Select translation language">
                      {translationOptions.map((option) => (
                        <button
                          key={option.value}
                          type="button"
                          className={`language-button ${selectedTranslationTargets.includes(option.value) ? 'active' : ''}`}
                          onClick={() => toggleTranslationTarget(option.value)}
                        >
                          {option.label}
                        </button>
                      ))}
                    </div>
                  </div>

                  {selectedTranslationTargets.length === 0 ? (
                    <div className="helper-text">Translation is off. Select a language to enable translation.</div>
                  ) : null}

                  {translationError ? (
                    <div className="error-box">
                      <strong>Translation:</strong> {translationError}
                    </div>
                  ) : null}

                  {selectedTranslationTargets.map((langCode) => {
                    const language = translationOptions.find((option) => option.value === langCode);
                    return (
                      <div key={langCode} className="translation-card">
                        <label htmlFor={`translation-output-${langCode}`} className="editor-label">
                          Live translation: {language?.label || langCode}
                        </label>
                        <textarea
                          id={`translation-output-${langCode}`}
                          className="editor-window translation-output"
                          value={translatedTextByLanguage[langCode] || ''}
                          readOnly
                          placeholder={`Translated text (${language?.label || langCode}) will appear here.`}
                        />
                      </div>
                    );
                  })}
                </div>

                <div className="transcription-right">
                  <textarea
                    id="transcript-editor"
                    className="editor-window"
                    value={transcriptText}
                    onChange={(event) => setTranscriptText(event.target.value)}
                    placeholder="Your live transcript will appear here. You can edit it as you go."
                  />
                </div>
              </div>
            </section>
          ) : activeView === 'transcribeSimple' ? (
            <section className="panel">
              <div className="toolbar-row">
                <div className="toolbar-actions">
                  <button
                    type="button"
                    className={`mic-button ${isSimpleListening ? 'listening' : ''}`}
                    onClick={isSimpleListening ? stopSimpleListening : startSimpleListening}
                  >
                    {isSimpleListening ? '⏹ Stop listening' : '🎤 Start listening'}
                  </button>
                  <button type="button" className="secondary-button" onClick={clearSimpleTranscript}>
                    Clear
                  </button>
                </div>
                <div className="language-buttons" role="group" aria-label="Select speaking language">
                  {languageOptions.map((option) => (
                    <button
                      key={`simple-${option.value}`}
                      type="button"
                      className={`language-button ${selectedLanguage === option.value ? 'active' : ''}`}
                      onClick={() => setSelectedLanguage(option.value)}
                    >
                      {option.label}
                    </button>
                  ))}
                </div>
              </div>

              <div className="transcription-layout" style={{ gridTemplateColumns: '1fr' }}>
                <div className="transcription-left">
                  <h3>Simple live preview</h3>
                  <div className="status-box">
                    <strong>Status:</strong> {simpleTranscriptionStatus}
                  </div>

                  {simpleTranscriptionError ? (
                    <div className="error-box">
                      <strong>Error:</strong> {simpleTranscriptionError}
                    </div>
                  ) : null}

                  {simpleInterimText ? (
                    <div className="interim-box">
                      <strong>Preview:</strong> {simpleInterimText}
                    </div>
                  ) : null}

                  <textarea
                    id="simple-transcript-editor"
                    className="editor-window"
                    value={simpleTranscriptText}
                    onChange={(event) => setSimpleTranscriptText(event.target.value)}
                    placeholder="Your live transcript will accumulate here. Copy it later when ready."
                  />
                </div>
              </div>
            </section>
          ) : (
            <section className="panel camera-panel">
              <div className="camera-layout">
                <div className="camera-left-pane">
                  <div className="camera-control-card">
                    <h3>Camera Controls</h3>
                    <div className="camera-action-groups">
                      <div className="camera-action-group">
                        <span className="camera-group-label">Camera</span>
                        <div className="toolbar-actions camera-actions">
                          <button type="button" className="mic-button" onClick={startCamera} disabled={cameraEnabled}>
                            Start
                          </button>
                          <button type="button" className="secondary-button" onClick={stopCamera}>
                            Stop
                          </button>
                          <button type="button" className="secondary-button camera-inline-button" onClick={openCameraViewInNewTab}>
                            Open in New Tab
                          </button>
                          <button type="button" className="secondary-button camera-inline-button" onClick={toggleCameraFullscreen}>
                            Full Screen
                          </button>
                        </div>
                      </div>

                      <div className="camera-action-group">
                        <span className="camera-group-label">Subtitle Listening</span>
                        <div className="toolbar-actions camera-actions">
                          <button
                            type="button"
                            className={`mic-button ${isCameraListening ? 'listening' : ''}`}
                            onClick={isCameraListening ? stopCameraListening : startCameraListening}
                          >
                            {isCameraListening ? 'Stop' : 'Start'}
                          </button>
                        </div>
                      </div>

                      <div className="camera-action-group">
                        <span className="camera-group-label">VLC Relay</span>
                        <div className="toolbar-actions camera-actions">
                          <button
                            type="button"
                            className={`mic-button ${isVlcStreaming ? 'listening' : ''}`}
                            onClick={isVlcStreaming ? stopVlcStream : startVlcStream}
                          >
                            {isVlcStreaming ? 'Stop Relay' : 'Start Relay'}
                          </button>
                        </div>
                      </div>
                    </div>
                  </div>

                  <div className="camera-control-card">
                    <div className="translation-toolbar camera-translation-toolbar-inline">
                      <span className="translation-label">Source language</span>
                      <div className="language-buttons" role="group" aria-label="Select subtitle source language">
                        {languageOptions.map((option) => (
                          <button
                            key={`cam-src-${option.value}`}
                            type="button"
                            className={`language-button ${cameraSourceLanguage === option.value ? 'active' : ''}`}
                            onClick={() => setCameraSourceLanguage(option.value)}
                          >
                            {option.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    <div className="translation-toolbar camera-translation-toolbar-inline">
                      <span className="translation-label">Subtitle language (optional)</span>
                      <div className="language-buttons" role="group" aria-label="Select subtitle target language">
                        {translationOptions.map((option) => (
                          <button
                            key={`cam-tgt-${option.value}`}
                            type="button"
                            className={`language-button ${cameraTargetLanguage === option.value ? 'active' : ''}`}
                            onClick={() => toggleCameraTargetLanguage(option.value)}
                          >
                            {option.label}
                          </button>
                        ))}
                      </div>
                    </div>

                    {!cameraTargetLanguage ? (
                      <div className="helper-text">Translation is off. Subtitles show source speech.</div>
                    ) : null}
                  </div>

                  <div className="camera-control-card">
                    <div className="status-box camera-compact-box">
                      <strong>Status:</strong> {cameraStatus}
                    </div>
                    <div className="status-box camera-compact-box">
                      <strong>VLC Relay:</strong> {vlcStatus}
                      <div className="vlc-url">Open in VLC: {vlcUrl}</div>
                    </div>

                    {cameraError ? (
                      <div className="error-box camera-compact-box">
                        <strong>Error:</strong> {cameraError}
                      </div>
                    ) : null}

                    {vlcError ? (
                      <div className="error-box camera-compact-box">
                        <strong>VLC Error:</strong> {vlcError}
                      </div>
                    ) : null}

                    {cameraInterimText ? (
                      <div className="interim-box camera-compact-box">
                        <strong>Heard:</strong> {cameraInterimText}
                      </div>
                    ) : null}
                  </div>
                </div>

                <div className="camera-right-pane">
                  <div className="camera-stage camera-stage-right">
                    <div ref={cameraStageRef} className="camera-stage-surface">
                    <video ref={cameraVideoRef} className="camera-video" autoPlay muted playsInline />
                    <div className="subtitle-overlay">{cameraSubtitle || 'Subtitles will appear here.'}</div>
                    </div>
                  </div>
                </div>
              </div>
            </section>
          )}
        </main>
      </div>
    </div>
  );
}

export default App;
