"""Sentence aggregator for clause-level ASR finals.

iFlytek RTASR emits finalized *clauses* ("王总您好" / "，感谢您抽时间"…).
We buffer clauses per speaker and flush a complete utterance when:
  - the speaker changes (diarization boundary — the strongest signal),
  - the buffer ends with sentence-final punctuation,
  - the buffer grows beyond a length cap, or
  - no new clause arrived for a short idle window (handled by caller's timer).
Leading punctuation on a clause belongs to the previous sentence and is
re-attached before buffering.
"""
import time

SENT_END = "。？！?!；;…"
PUNCT = "，。？！?!,；;、…　 "
MAX_LEN = 120
IDLE_FLUSH_SECONDS = 3.0


class SentenceAggregator:
    def __init__(self, emit):
        """emit: async fn(speaker: str, text: str) called with each full sentence."""
        self.emit = emit
        self.speaker: str | None = None
        self.buf = ""
        self.last_add = 0.0

    async def add(self, speaker: str, text: str):
        text = text.strip()
        if not text:
            return
        # leading punctuation closes the previous sentence
        lead = ""
        while text and text[0] in PUNCT:
            lead += text[0]
            text = text[1:]
        if lead and self.buf:
            self.buf += lead.strip()
            if self.buf and self.buf[-1] in SENT_END:
                await self._flush()
        if not text:
            return
        if self.speaker is not None and speaker != self.speaker:
            await self._flush()
        self.speaker = speaker
        self.buf += text
        self.last_add = time.time()
        if (self.buf and self.buf[-1] in SENT_END) or len(self.buf) >= MAX_LEN:
            await self._flush()

    async def idle_check(self):
        """Call periodically: flush if the buffer has gone quiet."""
        if self.buf and time.time() - self.last_add > IDLE_FLUSH_SECONDS:
            await self._flush()

    async def close(self):
        await self._flush()

    async def _flush(self):
        if self.buf and self.speaker is not None:
            text, speaker = self.buf, self.speaker
            self.buf = ""
            await self.emit(speaker, text)
