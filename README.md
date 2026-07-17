# Removedor de Silencio

Remove automaticamente trechos silenciosos de videos usando **ffmpeg** — sem inteligencia artificial, sem dependencias pesadas.

## Requisitos

- Python 3.8+
- FFmpeg instalado (`ffmpeg` e `ffprobe` no PATH)
- Tkinter (geralmente ja vem com Python)

## Instalacao

```bash
git clone https://github.com/elizeubarbosaabreu/removedor-silencio.git
cd removedor-silencio
pip install -r requirements.txt
python app.py
```

## Como funciona

1. O ffmpeg detecta trechos silenciosos com o filtro `silencedetect`
2. Os silencios sao invertidos para identificar onde ha fala
3. Trechos de fala proximos sao unidos automaticamente
4. O video e cortado e os trechos sao juntados com **crossfade** (transicao suave) entre eles

## Parametros

| Parametro | Descricao | Padrao |
|---|---|---|
| **Sensibilidade (dB)** | Nivel de ruido para considerar silencio | -30 dB |
| **Silencio minimo (s)** | Duracao minima de silencio para ser removido | 0.5 s |
| **Juntar silencios proximos (s)** | Gap maximo entre silencios para unir | 0.4 s |
| **Crossfade (s)** | Duracao da transicao entre cortes | 0.15 s |

## Dicas

- Para **videos com muito ruido de fundo**, diminua a sensibilidade (ex: -40 dB)
- Para **cortes mais suaves**, aumente o crossfade (ex: 0.3 s)
- Para **rapidez maxima**, deixe crossfade em 0 (concatenacao direta)
- O botao **"Visualizar silencios"** mostra a analise sem processar o video

## Uso via terminal

```bash
# Com interface grafica
python app.py

# Sem interface (futuro)
python app.py video.mp4 -o saida.mp4
```

## Licenca

MIT
