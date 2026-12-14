# research/android-vk — лаборатория Android-разбора VK

Раскладка (тяжёлое в `.gitignore` этого каталога, в git не попадает):

| Каталог | Что внутри |
|---|---|
| `downloads/` | Скачанные бандлы: `vk-8.205-61630.xapk` (armeabi-v7a вариант, APKPure CDN, SHA-256 сверен) |
| `tools/` | jadx 1.5.7, apktool 3.0.3, bundletool 1.18.3, platform-tools (adb), `jadx-headless-mcp-0.7.1-all.jar` для rea |
| `work/bundle/` | Распакованный XAPK: `base.apk`, `config.armeabi_v7a.apk`, `config.en.apk`, `config.mdpi.apk` |
| `work/apktool/` | apktool-декод base.apk (smali по 21 dex, манифест, ресурсы) |
| `work/jadx/`, `work/jadx-dex11/13/14/` | jadx-источники; основной прогон неполный (~54%), dex11/13/14 догружены отдельно |
| `work/libs/` | Нативные либы split-конфига (armeabi-v7a, 39 файлов) |
| `work/merged-armeabi.apk` | base.apk + либы из split одним архивом — вход для rea JNI-bindings |
| `work/rea-out/` | rea/Ghidra декомпиляция `libvkcore` (180 ф.) и `libplain` (96 ф.) |
| `notes/` | Evidence JSON от rea (ELF-зависимости, JNI-bindings, decompile), логи jadx/apktool |

## Воспроизведение

```bash
# инструменты уже в tools/; rea JNI нужен jadx-headless-mcp:
export REA_JADX_MCP_JAR=$PWD/tools/jadx-headless-mcp-0.7.1-all.jar

# merged APK из бандла (python zipfile: copy base.apk, добавить lib/* из config.apk)
rea inspect-android-jni-bindings work/merged-armeabi.apk \
  --query '{"class_name":"com.vk.push.authsdk.Plain"}' \
  --detail summary --evidence_output notes/<имя>-evidence.json

# натив: rea decompile-all требует явного провайдера (auto неоднозначен ghidra/ida)
rea decompile-all work/libs/lib/armeabi-v7a/libvkcore.so --provider ghidra \
  --output work/rea-out/libvkcore
```

Выводы и гипотезы — единственный канонический источник:
`.context/vk-android-static-report.md`. Статус задач — `BACKLOG.md` в корне.
