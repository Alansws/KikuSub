/**
 * 原生文件框的扩展名清单（唯一真源）。
 *
 * 为什么单独一个文件：macOS 原生框**默认选中第一组过滤器**，不在里面的扩展名在对话框里是
 * 灰的、根本点不到。2026-12-12 用户报「导入页选不了 MP3 / WAV」就是这个原因——后端
 * `server/media.py::MEDIA_SUFFIXES` 早就支持纯音频，是入口把人挡在门外。
 *
 * 另外 `main.cjs` 有 1537 行的体积预算（`tests/test_big_file_budget.py`），
 * 清单搬出来顺手把行数让给了真正的接线。
 *
 * 与后端同口径的判据：这里是「对话框里能不能选中」，不是「能不能解码」——
 * 后者由 `server/media.py` 的 ffprobe 决定，两边不要互相抄成唯一真源。
 */

const VIDEO_EXTENSIONS = [
  'mkv', 'mp4', 'mov', 'm4v', 'webm', 'avi', 'ts', 'flv', 'wmv', 'mpg', 'mpeg', 'ogv',
];

/** 与 `server/media.py::MEDIA_SUFFIXES` 的音频部分逐项对齐（`aif` 是 `aiff` 的常见同义后缀）。 */
const AUDIO_EXTENSIONS = ['wav', 'mp3', 'flac', 'm4a', 'aac', 'ogg', 'opus', 'wma', 'aiff', 'aif'];

const SUBTITLE_EXTENSIONS = ['srt', 'vtt'];

/**
 * 导入页 / ⌘O 的过滤器。
 *
 * 第一组「音视频」必须同时含视频与音频：用户按默认选中项找文件，
 * 分成「视频」「音频」两组反而会让纯音频素材在默认视图里消失。
 */
function importFilters() {
  return [
    { name: '音视频', extensions: [...VIDEO_EXTENSIONS, ...AUDIO_EXTENSIONS] },
    { name: '视频', extensions: VIDEO_EXTENSIONS },
    { name: '音频', extensions: AUDIO_EXTENSIONS },
    { name: '字幕', extensions: SUBTITLE_EXTENSIONS },
    { name: '全部文件', extensions: ['*'] },
  ];
}

module.exports = { AUDIO_EXTENSIONS, SUBTITLE_EXTENSIONS, VIDEO_EXTENSIONS, importFilters };
