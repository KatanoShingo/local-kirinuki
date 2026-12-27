# ラデオンでの Whisper 対応 設計

日付: 2026-12-28

## 目的

見どころチェッカーの文字起こしを、NVIDIA GPU に加えて AMD Radeon の単体GPUでも GPU 処理できるようにする。対象は RX 6000 / 7000 / 9000 系で、Windows 10 と Windows 11 の両方。セットアップは今と同じく `setup.bat` 一回で、GPU に合わせて必要なものを入れる。

## 決めたこと

- NVIDIA で CUDA が使えるときは、今どおり faster-whisper を使う。
- ラデオンのときは、whisper.cpp の Windows Vulkan 版で文字起こしする。通常の AMD ドライバに含まれる Vulkan を使い、ROCm は入れない。
- 画面の装置選択は今と同じ GPU / CPU。内部の GPU 値も `cuda` のままにする。ラデオンで GPU を選んだときだけ、実行時に Vulkan 経路へ振る。
- GPU を選んだ処理が失敗したときは、CPU に落とさずエラーにする。
- 対象外のラデオン（RX 5000 以前、内蔵GPU）と Intel GPU は、今回の対象に含めない。

## 全体の動き

1. 起動時と解析前に GPU を調べる。
2. `nvidia-smi` と CTranslate2 の CUDA が使えるときは、装置を GPU（`cuda`）とし、faster-whisper を使う。NVIDIA とラデオンが両方あるPCでも、CUDA が使えるときはこちらを優先する。
3. CUDA が使えず、対象のラデオン単体GPUがあり、Vulkan 版の `whisper-cli.exe` と `vulkan-1.dll` が使えるときは、装置を GPU（`cuda`）とし、whisper.cpp の Vulkan 実行を使う。
4. どちらも使えないときは CPU とする。NVIDIA 機の CPU は faster-whisper、ラデオン機の CPU は whisper.cpp の CPU 実行（`--no-gpu`）を使う。Vulkan 版の取得に失敗して CPU 版だけ入っているときも、whisper.cpp の CPU 実行を使う。whisper.cpp の実行ファイルが一つも無いときは、faster-whisper の CPU を使う。
5. 画面の GPU 欄には、検出したカード名を出す。ラデオンなら `AMD Radeon RX 7800 XT / 16GB` のように出す。

ラデオンの検出は、Windows の画面アダプタ情報（`Win32_VideoController`）を使う。名前に `Radeon RX 6`、`Radeon RX 7`、`Radeon RX 9` を含む単体GPUを対象とする。VRAM はアダプタ情報から取る。Windows の `AdapterRAM` は 4GB 付近で頭打ちになることがあるので、そのときは名前だけ出す。

## 追加・変更するファイル

| ファイル | 役割 |
|---|---|
| `app/hardware.py` | NVIDIA に加えてラデオンと Vulkan の可否を調べ、実行時の装置を返す |
| `app/whisper_cpp.py` | whisper.cpp の取得確認、モデル準備、`whisper-cli` 実行、結果の読み取り |
| `app/transcribe.py` | GPU / CPU の選択に応じて faster-whisper と whisper.cpp を振り分ける |
| `app/estimate.py` | GPU 選択時は今の GPU 向け予測を使う |
| `app/main.py` | GPU が使えないときの判定を、ラデオンの Vulkan 可否も含めて行う |
| `app/static/app.js` | GPU が使える条件を、CUDA 専用の判定から実行時の GPU 可否に合わせる |
| `setup.bat` | ラデオン機のときだけ Vulkan 版（失敗時は CPU 版）と ggml モデルを入れる |
| `app/whisper_cpp_pins.py` | 配布物の URL と SHA-256 |
| `.gitignore` | `tools/` を追加する |
| `README.md` | NVIDIA またはラデオン GPU で動くこと、Vulkan が使えないときは CPU になることを書く |
| `tests/test_hardware.py` | ラデオン検出 |
| `tests/test_device.py` | GPU 選択時の振り分けと、GPU 失敗時に CPU へ落とさないこと |
| `tests/test_whisper_cpp.py` | whisper.cpp の結果読み取りとコマンド組み立て |
| `tests/test_batch_files.py` | `setup.bat` がラデオン時だけ Vulkan 版を入れること |

## セットアップ

`setup.bat` は今の処理のあと、GPU を見て分岐する。

- NVIDIA 機: 今どおり faster-whisper と CUDA 用 DLL を使い、`large-v3-turbo` を準備する。Vulkan 版も ggml モデルも入れない。
- ラデオン機: 次を行う。
  1. Vulkan 版 zip を取得し、SHA-256 を照合してから `tools/whisper-vulkan/` に展開する。
  2. Vulkan 版の取得か照合に失敗したときは、CPU 版 zip を同じ手順で `tools/whisper-cpu/` に入れる。セットアップ自体は止めない。
  3. `ggml-large-v3-turbo.bin` と VAD モデルを `data/models/` に置く。
  4. 画面用の GPU 検出ができる状態にする。

すでにファイルがあり、ハッシュが一致するときは再取得しない。`setup.bat` は今と同じく Shift-JIS で保存する。

### 固定する配布物

公式の whisper.cpp には Windows Vulkan 版がないため、版とハッシュを固定した Windows x64 向け配布物を使う。

| 用途 | URL | SHA-256 |
|---|---|---|
| Vulkan 版 | `https://github.com/phonology024/babelscribe/releases/download/v0.4.0/whisper-cli-windows-x64-vulkan.zip` | `dba378fc25326203b57b41476ecc81c2ab5881bcd46b4b1b2a2e4a184eeeea25` |
| CPU 版 | `https://github.com/phonology024/babelscribe/releases/download/v0.4.0/whisper-cli-windows-x64-cpu.zip` | `34743845679c1bc0cd30b87efcc95b3393fdd936a2252e0bfd466e7e02438121` |

Whisper 本体の ggml モデルは `https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-<level>.bin` から取る。レベル名は今の `tiny`、`base`、`small`、`medium`、`large-v3`、`large-v3-turbo` に対応する。量子化版は使わない。

| ファイル | SHA-256 |
|---|---|
| `ggml-tiny.bin` | `be07e048e1e599ad46341c8d2a135645097a538221678b7acdd1b1919c6e1b21` |
| `ggml-base.bin` | `60ed5bc3dd14eea856493d334349b405782ddcaf0028d4b5df4088345fba2efe` |
| `ggml-small.bin` | `1be3a9b2063867b937e64e2ec7483364a79917e157fa98c5d94b5c1fffea987b` |
| `ggml-medium.bin` | `6c14d5adee5f86394037b4e4e8b59f1673b6cee10e3cf0b11bbdbee79c156208` |
| `ggml-large-v3.bin` | `64d182b440b98d5203c4f9bd541544d84c605196c4f7b845dfa11fb23594d1e2` |
| `ggml-large-v3-turbo.bin` | `1fc70f774d38eb169993ac391eea357ef47c88757ef72ee5943879b7e8e2bc69` |
| `ggml-silero-v6.2.0.bin` | `2aa269b785eeb53a82983a20501ddf7c1d9c48e33ab63a41391ac6c9f7fb6987` |

VAD モデルは `https://huggingface.co/ggml-org/whisper-vad/resolve/main/ggml-silero-v6.2.0.bin` を使う。取得後に SHA-256 を照合し、一致しないファイルは使わない。

画面で別レベルを選んだときは、その ggml モデルが無ければ解析開始前に取得する。faster-whisper が選んだレベルをその場で取る動きに合わせる。

## 文字起こし

ラデオン経路でも、今と同じく音声を約3分ごとに分け、2秒重ねて処理する。各区間は ffmpeg で 16 kHz モノラル WAV にしてから `whisper-cli` に渡す。

`whisper-cli` には次を渡す。

- モデルファイル
- 入力 WAV
- 言語 `ja`
- `--vad` と VAD モデル
- GPU 選択時は Vulkan 実行、CPU 選択時は `--no-gpu`
- 結果は JSON で受け取る

読み取った区間は、今と同じ `{start, end, text}` に直し、重ね部分の重複を除いてつなぐ。進捗表示、予測時間、中断の画面はそのまま使う。中断したときは、動いている `whisper-cli` を止める。

予測時間の初期値は、GPU 選択時は今の CUDA 向けの控えめな値、CPU 選択時は今の CPU 向けの値を使う。解析中は実際の進み具合で更新する。

保存する `model_info` は今と同じ `モデル名/cuda` または `モデル名/cpu` とする。

## 画面とエラー

- GPU / CPU の選択、GPU 名、予測時間の出し方は今と同じ。
- ラデオンで GPU を選んだのに Vulkan が使えないときは、解析開始を止め、「GPUが使えないため、CPUを選んでください」と返す。
- GPU を選んだ処理の途中で Vulkan 実行が失敗したときも、CPU ではやり直さない。
- README の必要環境を「できれば NVIDIA またはラデオン GPU」に直す。NVIDIA では CUDA、ラデオンでは Vulkan が使えないときに CPU になると書く。すでにセットアップ済みのラデオン機では、`setup.bat` をもう一度実行する、とも書く。

## テスト

- アダプタ名が対象ラデオンで、CUDA が無く、Vulkan 版があるとき、実行時の装置が GPU になる。
- 対象外のラデオン名や、Vulkan 版が無いときは CPU になる。
- NVIDIA で CUDA が使えるときは、今どおり faster-whisper の GPU になる。
- GPU を選んだラデオン経路が失敗しても、CPU では再試行しない。
- whisper.cpp の JSON から開始・終了・本文を取り、区間の時刻が元音声の時刻になる。
- `setup.bat` にラデオン判定と Vulkan 版の取得があり、Shift-JIS のままである。
- 既存のテストがすべて通る。

この開発PCは NVIDIA GeForce RTX 3060 なので、自動テストは検出と振り分けを模擬して確認する。ラデオン実機での文字起こしは、対象PCで `setup.bat` を実行して確かめる。

## 対象外

- ROCm による faster-whisper の実行
- RX 5000 以前、Radeon 内蔵GPU、Intel GPU
- NVIDIA 機での whisper.cpp への切り替え
- whisper.cpp の自前ビルド
- 画面の装置選択を GPU / CPU 以外に増やすこと
