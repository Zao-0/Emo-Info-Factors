import base64
import hashlib
import json
import math
import os
import re
import subprocess
from concurrent.futures import ThreadPoolExecutor, as_completed
import ffmpeg
from PIL import Image, ImageDraw, ImageFont

from app.utils.logger import get_logger
from app.utils.path_helper import get_app_dir

logger = get_logger(__name__)
class VideoReader:
    def __init__(self,
                 video_path: str,
                 grid_size=(3, 3),
                 frame_interval=2,
                 dedupe_enabled=True,
                 unit_width=960,
                 unit_height=540,
                 save_quality=90,
                 font_path="fonts/arial.ttf",
                 frame_dir=None,
                 grid_dir=None,
                 grid_window_seconds=None):
        self.video_path = video_path
        self.grid_size = grid_size
        self.frame_interval = frame_interval
        self.dedupe_enabled = dedupe_enabled
        self.unit_width = unit_width
        self.unit_height = unit_height
        self.requested_unit_size = (unit_width, unit_height)
        self.source_video_size = None
        self.preserve_aspect_ratio = False
        self.save_quality = save_quality
        self.frame_dir = frame_dir or get_app_dir("output_frames")
        self.grid_dir = grid_dir or get_app_dir("grid_output")
        print(f"视频路径：{video_path}",self.frame_dir,self.grid_dir)
        self.font_path = font_path
        if grid_window_seconds is not None and (isinstance(grid_window_seconds, bool)
                or not isinstance(grid_window_seconds, int) or grid_window_seconds <= 0):
            raise ValueError("grid_window_seconds must be a positive integer")
        self.grid_window_seconds = grid_window_seconds
        self.grid_time_ranges = []
        self.duration_seconds = None
        self.sampling_timestamps = []
        self.deduplicated_timestamps = []

    @staticmethod
    def _calculate_file_md5(file_path: str) -> str:
        hasher = hashlib.md5()
        with open(file_path, "rb") as f:
            for chunk in iter(lambda: f.read(8192), b""):
                hasher.update(chunk)
        return hasher.hexdigest()

    def format_time(self, seconds: float) -> str:
        mm = int(seconds // 60)
        ss = int(seconds % 60)
        return f"{mm:02d}_{ss:02d}"

    def extract_time_from_filename(self, filename: str) -> float:
        match = re.search(r"frame_(\d+)_(\d{2})\.jpg", filename)
        if match:
            mm, ss = map(int, match.groups())
            return mm * 60 + ss
        return float('inf')

    def _extract_single_frame(self, ts: int) -> str | None:
        """提取单帧，返回输出路径或 None（失败时）。"""
        time_label = self.format_time(ts)
        output_path = os.path.join(self.frame_dir, f"frame_{time_label}.jpg")
        cmd = ["ffmpeg", "-ss", str(ts), "-i", self.video_path, "-frames:v", "1", "-q:v", "2", "-y", output_path,
               "-hide_banner", "-loglevel", "error"]
        try:
            subprocess.run(cmd, check=True)
            return output_path
        except subprocess.CalledProcessError:
            return None

    def extract_frames(self, max_frames=None) -> list[str]:

        try:
            os.makedirs(self.frame_dir, exist_ok=True)
            probe = ffmpeg.probe(self.video_path)
            duration = float(probe["format"]["duration"])
            stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), {})
            width, height = int(stream.get("width") or 0), int(stream.get("height") or 0)
            self.source_video_size = [width, height] if width and height else None
            self.unit_width, self.unit_height = self.requested_unit_size
            self.preserve_aspect_ratio = bool(self.grid_window_seconds and height > width > 0)
            if self.preserve_aspect_ratio and self.unit_width > self.unit_height:
                self.unit_width, self.unit_height = self.unit_height, self.unit_width
            if not math.isfinite(duration) or duration <= 0:
                raise ValueError("video duration must be positive and finite")
            if not isinstance(self.frame_interval, int) or self.frame_interval <= 0:
                raise ValueError("frame_interval must be a positive integer")
            timestamps = list(range(0, math.ceil(duration), self.frame_interval))
            if max_frames is not None and len(timestamps) > max_frames:
                raise ValueError("max_frames would truncate whole-video sampling")
            self.duration_seconds = duration
            self.sampling_timestamps = timestamps
            self.deduplicated_timestamps = []

            # 并行提取帧
            max_workers = min(os.cpu_count() or 4, 8, len(timestamps))
            frame_results: dict[int, str | None] = {}
            with ThreadPoolExecutor(max_workers=max_workers) as pool:
                futures = {pool.submit(self._extract_single_frame, ts): ts for ts in timestamps}
                for future in as_completed(futures):
                    ts = futures[future]
                    frame_results[ts] = future.result()

            missing_timestamps = [ts for ts in timestamps
                                  if not frame_results.get(ts) or not os.path.exists(frame_results[ts])]
            if missing_timestamps:
                raise ValueError(f"frame extraction incomplete: {len(missing_timestamps)} frames missing")

            # 按时间戳顺序整理结果，并进行去重
            image_paths = []
            last_hash = None
            for ts in timestamps:
                output_path = frame_results.get(ts)
                if not output_path or not os.path.exists(output_path):
                    continue

                if self.dedupe_enabled:
                    frame_hash = self._calculate_file_md5(output_path)
                    if frame_hash == last_hash:
                        os.remove(output_path)
                        self.deduplicated_timestamps.append(ts)
                        continue
                    last_hash = frame_hash

                image_paths.append(output_path)
            return image_paths
        except Exception as e:
            logger.error(f"分割帧发生错误：{str(e)}")
            raise ValueError("视频处理失败")

    def group_images(self) -> list[list[str]]:
        image_files = [os.path.join(self.frame_dir, f) for f in os.listdir(self.frame_dir) if
                       f.startswith("frame_") and f.endswith(".jpg")]
        image_files.sort(key=lambda f: self.extract_time_from_filename(os.path.basename(f)))
        group_size = self.grid_size[0] * self.grid_size[1]
        if self.grid_window_seconds is None:
            return [image_files[i:i + group_size] for i in range(0, len(image_files), group_size)]
        windows = {}
        for path in image_files:
            timestamp = self.extract_time_from_filename(os.path.basename(path))
            window = int(timestamp // self.grid_window_seconds)
            windows.setdefault(window, []).append(path)
        return [files[i:i + group_size] for files in windows.values()
                for i in range(0, len(files), group_size)]

    def concat_images(self, image_paths: list[str], name: str) -> str:
        os.makedirs(self.grid_dir, exist_ok=True)
        font = ImageFont.truetype(self.font_path, 48) if os.path.exists(self.font_path) else ImageFont.load_default()
        images = []

        for path in image_paths:
            img = Image.open(path).convert("RGB")
            if self.preserve_aspect_ratio:
                scale = min(self.unit_width / img.width, self.unit_height / img.height)
                size = (max(1, round(img.width * scale)), max(1, round(img.height * scale)))
                fitted = img.resize(size, Image.Resampling.LANCZOS)
                img = Image.new("RGB", (self.unit_width, self.unit_height), (0, 0, 0))
                img.paste(fitted, ((self.unit_width - size[0]) // 2, (self.unit_height - size[1]) // 2))
            else:
                img = img.resize((self.unit_width, self.unit_height), Image.Resampling.LANCZOS)
            timestamp = re.search(r"frame_(\d+)_(\d{2})\.jpg", os.path.basename(path))
            time_text = f"{timestamp.group(1)}:{timestamp.group(2)}" if timestamp else ""
            draw = ImageDraw.Draw(img)
            draw.text((10, 10), time_text, fill="yellow", font=font, stroke_width=1, stroke_fill="black")
            images.append(img)

        cols, rows = self.grid_size
        grid_img = Image.new("RGB", (self.unit_width * cols, self.unit_height * rows), (255, 255, 255))

        for i, img in enumerate(images):
            x = (i % cols) * self.unit_width
            y = (i // cols) * self.unit_height
            grid_img.paste(img, (x, y))

        save_path = os.path.join(self.grid_dir, f"{name}.jpg")
        grid_img.save(save_path, quality=self.save_quality)
        return save_path

    def encode_images_to_base64(self, image_paths: list[str]) -> list[str]:
        base64_images = []
        for path in image_paths:
            with open(path, "rb") as img_file:
                encoded_string = base64.b64encode(img_file.read()).decode("utf-8")
                base64_images.append(f"data:image/jpeg;base64,{encoded_string}")
        return base64_images

    def run(self)->list[str]:
        logger.info("开始提取视频帧...")
        self.grid_time_ranges = []
        try:
            # 确保目录存在
            print(self.frame_dir,self.grid_dir)
            os.makedirs(self.frame_dir, exist_ok=True)
            os.makedirs(self.grid_dir, exist_ok=True)
            manifest_path = os.path.join(self.grid_dir, "grid_manifest.json")
            if os.path.exists(manifest_path):
                os.remove(manifest_path)
            #清空帧文件夹
            for file in os.listdir(self.frame_dir):
                if file.startswith("frame_"):
                    os.remove(os.path.join(self.frame_dir, file))
            print(self.frame_dir,self.grid_dir)
            #清空网格文件夹
            for file in os.listdir(self.grid_dir):
                if file.startswith("grid_"):
                    os.remove(os.path.join(self.grid_dir, file))
            print(self.frame_dir,self.grid_dir)
            self.extract_frames()
            print("2#3",self.frame_dir,self.grid_dir)
            logger.info("开始拼接网格图...")
            image_paths = []
            manifest_grids = []
            groups = self.group_images()
            for idx, group in enumerate(groups, start=1):
                if len(group) < self.grid_size[0] * self.grid_size[1]:
                    logger.info(f"第 {idx} 组保留 {len(group)} 张尾帧，剩余格子留白")
                out_path = self.concat_images(group, f"grid_{idx}")
                image_paths.append(out_path)
                frame_timestamps = [self.extract_time_from_filename(os.path.basename(path)) for path in group]
                time_range = {"start": frame_timestamps[0], "end": frame_timestamps[-1],
                              "frame_timestamps": frame_timestamps}
                self.grid_time_ranges.append(time_range)
                manifest_grids.append({"filename": os.path.basename(out_path), **time_range})

            logger.info("📤 开始编码图像...")
            urls = self.encode_images_to_base64(image_paths)
            with open(manifest_path, "w", encoding="utf-8") as manifest_file:
                json.dump({"schema_version": 1, "status": "complete",
                           "duration_seconds": self.duration_seconds,
                           "frame_interval_seconds": self.frame_interval,
                           "grid_window_seconds": self.grid_window_seconds,
                           "grid_size": list(self.grid_size),
                           "unit_size": [self.unit_width, self.unit_height],
                           "source_video_size": self.source_video_size,
                           "aspect_ratio_preserved": self.preserve_aspect_ratio,
                           "dedupe_enabled": self.dedupe_enabled,
                           "sampling_timestamps": self.sampling_timestamps,
                           "deduplicated_timestamps": self.deduplicated_timestamps,
                           "grids": manifest_grids}, manifest_file, ensure_ascii=False, indent=2)
            return urls
        except Exception as e:
            logger.error(f"发生错误：{str(e)}")
            raise ValueError("视频处理失败")


