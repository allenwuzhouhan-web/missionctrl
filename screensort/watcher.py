import time
import logging
from pathlib import Path

from watchdog.observers.polling import PollingObserver
from watchdog.events import FileSystemEventHandler

from config import WATCH_DIR, SCREENSHOT_PATTERN
from screensort.analyzer import analyze_screenshot
from screensort.sorter import sort_screenshot

logger = logging.getLogger("screensort.watcher")


class ScreenshotHandler(FileSystemEventHandler):
    def __init__(self):
        self._processed = set()

    def on_created(self, event):
        if event.is_directory:
            return

        path = Path(event.src_path)

        if not SCREENSHOT_PATTERN.match(path.name):
            return

        if path.name in self._processed:
            return

        self._processed.add(path.name)
        logger.info(f"Detected screenshot: {path.name}")

        # Wait for file write to complete
        time.sleep(0.5)

        if not path.exists():
            logger.warning(f"File disappeared before processing: {path.name}")
            return

        try:
            analysis = analyze_screenshot(path)
            logger.info(f"Gemini analysis: {analysis}")
            sort_screenshot(path, analysis)
        except Exception as e:
            logger.error(f"Failed to process {path.name}: {e}")


def _process_existing(handler):
    """Process any matching screenshots already on the Desktop."""
    for path in WATCH_DIR.iterdir():
        if path.is_file() and SCREENSHOT_PATTERN.match(path.name):
            logger.info(f"Found existing screenshot: {path.name}")
            handler._processed.add(path.name)
            try:
                analysis = analyze_screenshot(path)
                logger.info(f"Gemini analysis: {analysis}")
                sort_screenshot(path, analysis)
            except Exception as e:
                logger.error(f"Failed to process {path.name}: {e}")


def start_watcher():
    observer = PollingObserver(timeout=2)
    handler = ScreenshotHandler()
    watch_path = str(WATCH_DIR)

    # Process any screenshots already sitting on the Desktop
    _process_existing(handler)

    observer.schedule(handler, watch_path, recursive=False)
    observer.start()
    logger.info(f"Watching {watch_path} for screenshots...")

    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        logger.info("Stopping watcher...")
        observer.stop()

    observer.join()
