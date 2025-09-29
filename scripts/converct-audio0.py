import os
import re
import time
import shutil
import tempfile
import subprocess
import pdfplumber
import wave
import audioop
from tkinter import Tk, messagebox
from tkinter.filedialog import askopenfilename

# ---- Config ----
OUTPUT_DIR = "audio"
VOICE_INDEX = 0         # mude para testar outra voz do Windows
RATE = 180
VOLUME = 1.0
CHUNK_CHARS = 3000
PREFER_MP3 = True       # se True, tenta gerar MP3
FFMPEG_RATE = "44100"   # taxa de saída quando usar ffmpeg (opcional)

def pick_pdf():
    Tk().withdraw()
    return askopenfilename(title="Selecione um PDF", filetypes=[("PDF files", "*.pdf")])

def extract_text_from_pdf(pdf_path: str) -> str:
    texto = []
    with pdfplumber.open(pdf_path) as pdf:
        for page in pdf.pages:
            t = page.extract_text() or ""
            if t.strip():
                texto.append(t)
    return "\n".join(texto).strip()

def safe_filename(name: str) -> str:
    keep = "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789- _"
    base = "".join(c if c in keep else "_" for c in name)
    base = "_".join(base.split())
    return (base or "arquivo")[:80]

def split_text_safely(text: str, max_chars: int) -> list:
    text = re.sub(r"[ \t]+", " ", text)
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if p.strip()]
    chunks, current = [], ""

    def flush():
        nonlocal current
        if current.strip():
            chunks.append(current.strip())
        current = ""

    for p in paragraphs:
        if len(p) <= max_chars:
            if len(current) + len(p) + 2 <= max_chars:
                current = (current + "\n\n" + p).strip() if current else p
            else:
                flush(); current = p
            continue

        sentences = re.split(r"(?<=[\.\!\?])\s+", p)
        for s in sentences:
            s = s.strip()
            if not s:
                continue
            if len(s) > max_chars:
                for i in range(0, len(s), max_chars):
                    part = s[i:i+max_chars]
                    if len(current) + len(part) + 1 <= max_chars:
                        current = (current + " " + part).strip() if current else part
                    else:
                        flush(); current = part
            else:
                if len(current) + len(s) + 1 <= max_chars:
                    current = (current + " " + s).strip() if current else s
                else:
                    flush(); current = s

    flush()
    return chunks

def find_ffmpeg() -> str | None:
    env = os.environ.get("FFMPEG_BIN")
    if env and os.path.isfile(env):
        return env
    return shutil.which("ffmpeg")

# --------- Geração com pyttsx3 (várias partes) ----------
def tts_pyttsx3_parts(texto: str, voice_index=0, rate=180, volume=1.0) -> list[str]:
    import pyttsx3
    chunks = split_text_safely(texto, CHUNK_CHARS)
    if not chunks:
        raise ValueError("Texto vazio após split.")

    engine = pyttsx3.init()
    tmp_wavs = []
    try:
        voices = engine.getProperty("voices")
        if voices:
            idx = max(0, min(voice_index, len(voices)-1))
            engine.setProperty("voice", voices[idx].id)
        engine.setProperty("rate", rate)
        engine.setProperty("volume", volume)

        for i, chunk in enumerate(chunks, start=1):
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=f".part{i}.wav")
            tmp.close()
            tmp_wavs.append(tmp.name)
            engine.save_to_file(chunk, tmp.name)

        print(f"[pyttsx3] Gerando {len(tmp_wavs)} partes...")
        engine.runAndWait()
        engine.stop()

        # pequena espera para garantir flush de arquivos no Windows
        time.sleep(0.3)
        return tmp_wavs

    finally:
        try:
            engine.stop()
        except Exception:
            pass

# --------- Caminho A: usar ffmpeg para juntar direto em MP3 ----------
def ffmpeg_concat_to_mp3(wav_paths: list[str], out_mp3: str, ffmpeg_bin: str):
    list_file = tempfile.NamedTemporaryFile(delete=False, suffix=".txt")
    list_file.close()
    # ffmpeg concat precisa de caminhos entre aspas simples e com / em vez de \
    with open(list_file.name, "w", encoding="utf-8") as f:
        for p in wav_paths:
            p_abs = os.path.abspath(p).replace("\\", "/")
            f.write(f"file '{p_abs}'\n")

    cmd = [
        ffmpeg_bin,
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", list_file.name,
        "-vn",
        "-ar", FFMPEG_RATE,
        "-ac", "2",
        "-c:a", "libmp3lame",
        "-b:a", "192k",
        out_mp3
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        os.remove(list_file.name)
    except Exception:
        pass
    print(f"[ffmpeg] ✅ MP3 final: {out_mp3}")

# --------- Caminho B: normalizar com audioop e concatenar via wave ----------
def normalize_wav(in_path: str, out_path: str, nch=1, sw=2, fr=22050):
    with wave.open(in_path, 'rb') as r:
        n_channels = r.getnchannels()
        sampwidth  = r.getsampwidth()
        framerate  = r.getframerate()
        frames     = r.readframes(r.getnframes())

    data = frames

    # sample width -> sw (bytes)
    if sampwidth != sw:
        data = audioop.lin2lin(data, sampwidth, sw)
        sampwidth = sw

    # channels -> nch
    if n_channels != nch:
        if n_channels == 2 and nch == 1:
            data = audioop.tomono(data, sampwidth, 0.5, 0.5)
            n_channels = 1
        elif n_channels == 1 and nch == 2:
            data = audioop.tostereo(data, sampwidth, 1.0, 1.0)
            n_channels = 2
        else:
            # casos exóticos: força mono
            data = audioop.tomono(data, sampwidth, 0.5, 0.5)
            n_channels = 1

    # framerate -> fr
    if framerate != fr:
        data, _ = audioop.ratecv(data, sampwidth, n_channels, framerate, fr, None)
        framerate = fr

    os.makedirs(os.path.dirname(out_path), exist_ok=True)
    with wave.open(out_path, 'wb') as w:
        w.setnchannels(nch)
        w.setsampwidth(sw)
        w.setframerate(fr)
        w.writeframes(data)

def concat_wavs_normalized(wav_paths: list[str], out_wav: str, target=(1,2,22050)):
    nch, sw, fr = target
    norm_paths = []
    try:
        for p in wav_paths:
            tmp = tempfile.NamedTemporaryFile(delete=False, suffix=".norm.wav")
            tmp.close()
            normalize_wav(p, tmp.name, nch=nch, sw=sw, fr=fr)
            norm_paths.append(tmp.name)

        with wave.open(norm_paths[0], 'rb') as w0:
            params = w0.getparams()
            frames = [w0.readframes(w0.getnframes())]

        for p in norm_paths[1:]:
            with wave.open(p, 'rb') as w:
                if w.getparams() != params:
                    raise ValueError("Falha inesperada na normalização de WAVs.")
                frames.append(w.readframes(w.getnframes()))

        os.makedirs(os.path.dirname(out_wav), exist_ok=True)
        with wave.open(out_wav, 'wb') as out:
            out.setparams(params)
            for frs in frames:
                out.writeframes(frs)
        print(f"[concat] ✅ WAV final: {out_wav}")

    finally:
        for p in norm_paths:
            try: os.remove(p)
            except Exception: pass

# ---------------- MAIN ----------------
def main():
    pdf_path = pick_pdf()
    if not pdf_path:
        messagebox.showwarning("Aviso", "Nenhum arquivo selecionado.")
        return

    texto = extract_text_from_pdf(pdf_path)
    if not texto:
        messagebox.showerror("Erro", "Não encontrei texto no PDF (pode ser digitalizado como imagem).")
        return

    os.makedirs(OUTPUT_DIR, exist_ok=True)
    base = safe_filename(os.path.splitext(os.path.basename(pdf_path))[0])
    out_wav = os.path.join(OUTPUT_DIR, f"{base}.wav")
    out_mp3 = os.path.join(OUTPUT_DIR, f"{base}.mp3")

    try:
        print("[Info] Usando TTS offline (pyttsx3)…")
        wav_parts = tts_pyttsx3_parts(texto, voice_index=VOICE_INDEX, rate=RATE, volume=VOLUME)

        ffmpeg_bin = find_ffmpeg()

        if PREFER_MP3 and ffmpeg_bin:
            # caminho A: junta direto em MP3 com ffmpeg (suporta parâmetros diferentes)
            ffmpeg_concat_to_mp3(wav_parts, out_mp3, ffmpeg_bin)
            messagebox.showinfo("Sucesso", f"Áudio gerado:\n{out_mp3}")
            print(f"✅ Gerado: {out_mp3}")
        else:
            # caminho B: normaliza e concatena WAV via Python puro
            concat_wavs_normalized(wav_parts, out_wav, target=(1, 2, 22050))
            if PREFER_MP3 and ffmpeg_bin:
                # (opcional) converter depois do WAV normalizado
                cmd = [ffmpeg_bin, "-y", "-i", out_wav, "-vn", "-ar", "44100", "-ac", "2", "-b:a", "192k", out_mp3]
                subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                messagebox.showinfo("Sucesso", f"Áudio gerado:\n{out_mp3}")
                print(f"✅ Gerado: {out_mp3}")
            else:
                msg = f"Áudio gerado (WAV):\n{out_wav}"
                if PREFER_MP3 and not ffmpeg_bin:
                    msg += "\n\n(Observação: ffmpeg não encontrado; mantendo WAV. Configure FFMPEG_BIN ou PATH para gerar MP3.)"
                messagebox.showinfo("Sucesso", msg)
                print(f"✅ Gerado: {out_wav}")

    except Exception as e:
        messagebox.showerror("Erro", f"Falhou ao gerar áudio: {e}")
        raise
    finally:
        # limpar partes
        for p in locals().get("wav_parts", []):
            try: os.remove(p)
            except Exception: pass

if __name__ == "__main__":
    main()
