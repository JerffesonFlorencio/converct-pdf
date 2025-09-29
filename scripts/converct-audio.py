import os
import pdfplumber
from tkinter import Tk, messagebox
from tkinter.filedialog import askopenfilename
import pyttsx3
from pydub import AudioSegment

# ---- Config ----
OUTPUT_DIR = "audio"     # pasta onde o MP3 vai ficar
RATE = 180               # 👈 VELOCIDADE da voz (quanto maior, mais rápido)
VOLUME = 1.0             # volume (0.0 a 1.0)
VOICE_INDEX = 0          # índice da voz disponível no sistema

def pick_pdf():
    Tk().withdraw()  # esconde a janela principal
    filepath = askopenfilename(
        title="Selecione um PDF",
        filetypes=[("PDF files", "*.pdf")]
    )
    return filepath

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
    return "_".join(base.split())[:80]

def tts_pyttsx3_to_mp3(texto: str, out_mp3: str):
    # cria pasta de saída
    os.makedirs(OUTPUT_DIR, exist_ok=True)

    # cria arquivo temporário WAV
    tmp_wav = out_mp3.replace(".mp3", ".wav")

    # inicializa engine
    engine = pyttsx3.init()
    voices = engine.getProperty("voices")
    if voices:
        idx = max(0, min(VOICE_INDEX, len(voices)-1))
        engine.setProperty("voice", voices[idx].id)

    engine.setProperty("rate", RATE)   # 👈 controla a velocidade da voz
    engine.setProperty("volume", VOLUME)

    # salva em WAV
    engine.save_to_file(texto, tmp_wav)
    engine.runAndWait()

    # converte WAV → MP3
    sound = AudioSegment.from_wav(tmp_wav)
    sound.export(out_mp3, format="mp3")

    # remove WAV temporário
    try:
        os.remove(tmp_wav)
    except:
        pass

def main():
    pdf_path = pick_pdf()
    if not pdf_path:
        messagebox.showwarning("Aviso", "Nenhum arquivo selecionado.")
        return

    texto = extract_text_from_pdf(pdf_path)
    if not texto:
        messagebox.showerror("Erro", "Não encontrei texto no PDF (pode ser imagem).")
        return

    base_name = os.path.splitext(os.path.basename(pdf_path))[0]
    base_name = safe_filename(base_name)
    out_mp3 = os.path.join(OUTPUT_DIR, f"{base_name}.mp3")

    try:
        tts_pyttsx3_to_mp3(texto, out_mp3)
        messagebox.showinfo("Sucesso", f"Áudio gerado:\n{out_mp3}")
        print(f"✅ Gerado: {out_mp3}")
    except Exception as e:
        messagebox.showerror("Erro", f"Falhou ao gerar áudio: {e}")
        raise

if __name__ == "__main__":
    main()
