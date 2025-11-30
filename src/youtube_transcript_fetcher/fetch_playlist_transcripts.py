#!/usr/bin/env python3
"""
Script to fetch transcripts for all videos in a YouTube playlist.

This script uses yt-dlp to extract video IDs from a playlist and
youtube-transcript-api to fetch transcripts for each video.
"""

import argparse
import json
import logging
import re
import sys
import traceback
from dataclasses import dataclass, asdict
from datetime import datetime
from pathlib import Path
from typing import List, Optional

import yt_dlp

# Import youtube-transcript-api
try:
    from youtube_transcript_api import YouTubeTranscriptApi
    from youtube_transcript_api._errors import (
        TranscriptsDisabled,
        NoTranscriptFound,
        VideoUnavailable,
    )
except ImportError as e:
    print(f"ERROR: Failed to import youtube-transcript-api: {e}", file=sys.stderr)
    raise

# Check available methods at module load time (will be logged when logger is configured)
_available_methods = [m for m in dir(YouTubeTranscriptApi) if not m.startswith('_')]
if not hasattr(YouTubeTranscriptApi, 'get_transcript'):
    print(f"WARNING: get_transcript not found. Available methods: {_available_methods}", file=sys.stderr)

# Configure logging (set up early so we can use it in imports)
logging.basicConfig(
    level=logging.INFO,
    format="%(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger(__name__)


@dataclass
class VideoTranscript:
    """Data class for storing video transcript information."""

    video_id: str
    video_title: str
    video_url: str
    transcript: List[dict]
    language: str
    success: bool
    error: Optional[str] = None


class PlaylistTranscriptFetcher:
    """Fetcher for YouTube playlist transcripts."""

    def __init__(self, output_file: str = "playlist_transcripts.json"):
        """
        Initialize the fetcher.

        Args:
            output_file: Path to output JSON file
        """
        self.output_file = Path(output_file)
        self.videos: List[VideoTranscript] = []
        # Detect available API method at initialization
        self._detect_api_method()

    def _extract_video_id(self, video_input: str) -> str:
        """
        Extract video ID from input, handling both ID and URL formats.
        
        Args:
            video_input: Video ID or YouTube URL
            
        Returns:
            Clean video ID
        """
        # If it's already just an ID (no special characters), return as-is
        if len(video_input) == 11 and video_input.replace('_', '-').replace('-', '').isalnum():
            return video_input
        
        # Try to extract from URL patterns
        patterns = [
            r'(?:v=|\/)([0-9A-Za-z_-]{11}).*',  # Standard YouTube URL
            r'youtube\.com\/watch\?v=([0-9A-Za-z_-]{11})',  # Full URL
            r'youtu\.be\/([0-9A-Za-z_-]{11})',  # Short URL
        ]
        
        for pattern in patterns:
            match = re.search(pattern, video_input)
            if match:
                return match.group(1)
        
        # If no pattern matches, assume it's already an ID
        return video_input

    def _detect_api_method(self):
        """Detect which method to use for fetching transcripts."""
        # According to the API documentation, we need to instantiate YouTubeTranscriptApi
        # and then call the fetch() method on the instance
        available_methods = [m for m in dir(YouTubeTranscriptApi) if not m.startswith('_')]
        logger.info(f"YouTubeTranscriptApi available methods: {available_methods}")
        
        # Create an instance of YouTubeTranscriptApi
        self._api_instance = YouTubeTranscriptApi()
        
        # Check if fetch method exists on the instance
        if hasattr(self._api_instance, 'fetch'):
            logger.debug("Using fetch method on YouTubeTranscriptApi instance")
        else:
            error_msg = f"fetch method not found on YouTubeTranscriptApi instance. Available methods: {available_methods}"
            logger.error(error_msg)
            print(f"ERROR: {error_msg}", file=sys.stderr)
            raise AttributeError(error_msg)

    def get_playlist_videos(self, playlist_url: str) -> List[dict]:
        """
        Extract video information from a YouTube playlist.

        Args:
            playlist_url: URL of the YouTube playlist

        Returns:
            List of dictionaries containing video_id, title, and url
        """
        ydl_opts = {
            "quiet": True,
            "no_warnings": True,
            "extract_flat": True,
            "ignoreerrors": False,  # Don't ignore errors, we want to know about them
        }

        try:
            logger.info(f"Extracting playlist information from: {playlist_url}")
            with yt_dlp.YoutubeDL(ydl_opts) as ydl:
                playlist_info = ydl.extract_info(playlist_url, download=False)
                videos = []

                if not playlist_info:
                    logger.error("No playlist information returned from yt-dlp")
                    return []

                logger.debug(f"Playlist info keys: {list(playlist_info.keys()) if isinstance(playlist_info, dict) else 'Not a dict'}")
                
                # Handle both direct entries and nested entries
                entries = None
                if "entries" in playlist_info:
                    entries = playlist_info["entries"]
                elif isinstance(playlist_info, list):
                    entries = playlist_info
                elif hasattr(playlist_info, "__iter__") and not isinstance(playlist_info, str):
                    # Try to iterate if it's iterable
                    entries = list(playlist_info)

                if entries:
                    logger.debug(f"Found {len(entries)} entries in playlist")
                    for idx, entry in enumerate(entries):
                        if entry is None:
                            logger.warning(f"Entry {idx} is None, skipping")
                            continue
                            
                        # Handle both dict and object-like entries
                        if isinstance(entry, dict):
                            video_id = entry.get("id") or entry.get("url")
                            title = entry.get("title") or entry.get("name") or "Unknown Title"
                        else:
                            # Try to get attributes if it's an object
                            video_id = getattr(entry, "id", None) or getattr(entry, "url", None)
                            title = getattr(entry, "title", None) or getattr(entry, "name", None) or "Unknown Title"

                        if not video_id:
                            logger.warning(f"Entry {idx} has no video ID, skipping. Entry: {entry}")
                            continue

                        # Extract video ID - handle both ID and URL formats
                        video_id = self._extract_video_id(str(video_id))
                        
                        # Validate video ID length (YouTube IDs are 11 characters)
                        if len(video_id) != 11:
                            logger.warning(f"Entry {idx} has invalid video ID length ({len(video_id)}): {video_id}, skipping")
                            continue

                        video_url = f"https://www.youtube.com/watch?v={video_id}"
                        videos.append(
                            {
                                "video_id": video_id,
                                "title": str(title),
                                "url": video_url,
                            }
                        )
                        logger.debug(f"Added video: {video_id} - {title}")
                else:
                    logger.warning("No entries found in playlist. Playlist might be empty or private.")

                logger.info(f"Successfully extracted {len(videos)} videos from playlist")
                if len(videos) == 0:
                    logger.warning("No videos extracted. The playlist might be empty, private, or the URL might be incorrect.")
                return videos
        except yt_dlp.utils.DownloadError as e:
            error_msg = f"yt-dlp download error: {str(e)}"
            logger.error(error_msg)
            logger.error(f"Traceback: {traceback.format_exc()}")
            print(error_msg, file=sys.stderr)
            print("This might indicate the playlist URL is invalid, the playlist is private, or there's a network issue.", file=sys.stderr)
            sys.exit(1)
        except Exception as e:
            error_msg = f"Error extracting playlist information: {type(e).__name__}: {str(e)}"
            logger.error(error_msg)
            logger.error(f"Traceback: {traceback.format_exc()}")
            print(error_msg, file=sys.stderr)
            sys.exit(1)

    def fetch_transcript(
        self, video_id: str, languages: Optional[List[str]] = None, skip_if_no_en: bool = True
    ) -> tuple:
        """
        Fetch transcript for a single video.

        Args:
            video_id: YouTube video ID
            languages: List of language codes to try (e.g., ['en', 'en-US'])
                       If None and skip_if_no_en is True, defaults to ['en']
            skip_if_no_en: If True, only try specified languages (no fallback)

        Returns:
            Tuple of (transcript_data, language_code, error_message) or (None, None, error_message) if failed
        """
        if languages is None:
            if skip_if_no_en:
                # Default to English only
                languages = ["en"]
            else:
                # Try common English variants
                languages = ["en", "en-US", "en-GB"]

        last_error = None
        errors_logged = []

        # Try each preferred language in order (no fallback)
        for lang in languages:
            try:
                logger.debug(f"  Trying language '{lang}' for video {video_id}")
                
                # According to the API docs: ytt_api.fetch(video_id, languages=['de', 'en'])
                # The fetch method returns a FetchedTranscript object that implements list-like interfaces
                fetched_transcript = self._api_instance.fetch(video_id, languages=[lang])
                
                # Convert FetchedTranscript to raw data (list of dicts)
                # The FetchedTranscript object has a to_raw_data() method
                if hasattr(fetched_transcript, 'to_raw_data'):
                    transcript_data = fetched_transcript.to_raw_data()
                else:
                    # If to_raw_data doesn't exist, try to iterate over it
                    # FetchedTranscript implements list interfaces, so we can convert it
                    transcript_data = [
                        {
                            'text': snippet.text if hasattr(snippet, 'text') else str(snippet),
                            'start': snippet.start if hasattr(snippet, 'start') else 0.0,
                            'duration': snippet.duration if hasattr(snippet, 'duration') else 0.0,
                        }
                        for snippet in fetched_transcript
                    ]
                
                # Get the language code from the fetched transcript
                language_code = lang
                if hasattr(fetched_transcript, 'language_code'):
                    language_code = fetched_transcript.language_code
                    
                logger.info(f"  Successfully fetched transcript in '{language_code}' for video {video_id}")
                return transcript_data, language_code, None
                    
            except (TranscriptsDisabled, VideoUnavailable, NoTranscriptFound) as e:
                # These are expected errors, continue to next language
                error_msg = f"{type(e).__name__}: {str(e)}"
                logger.debug(f"  {error_msg}")
                last_error = error_msg
                errors_logged.append(error_msg)
                continue
            except TypeError as e:
                # Parameter error - log and try next language
                error_msg = f"TypeError with language '{lang}': {str(e)}"
                logger.warning(f"  {error_msg}")
                last_error = error_msg
                errors_logged.append(error_msg)
                continue
            except Exception as e:
                error_msg = f"Unexpected error fetching transcript for video {video_id} (language: {lang}): {type(e).__name__}: {str(e)}"
                logger.warning(f"  {error_msg}")
                logger.debug(f"  Traceback: {traceback.format_exc()}")
                last_error = error_msg
                errors_logged.append(error_msg)
                continue

        # If all attempts failed, return None (no fallback)
        all_errors = "; ".join(errors_logged[:3])  # Show first 3 errors
        if len(errors_logged) > 3:
            all_errors += f" ... and {len(errors_logged) - 3} more errors"
        logger.error(f"  Failed to fetch transcript for video {video_id}. Errors: {all_errors}")
        return None, None, last_error or "No transcript available in requested languages"

    def fetch_playlist_transcripts(
        self,
        playlist_url: str,
        languages: Optional[List[str]] = None,
        save_incremental: bool = True,
        skip_video_ids: Optional[List[str]] = None,
    ) -> List[VideoTranscript]:
        """
        Fetch transcripts for all videos in a playlist.

        Args:
            playlist_url: URL of the YouTube playlist
            languages: List of language codes to prefer (e.g., ['en', 'en-US'])
            save_incremental: Whether to save after each video (default: True)
            skip_video_ids: List of video IDs to skip (default: None)

        Returns:
            List of VideoTranscript objects
        """
        if skip_video_ids is None:
            skip_video_ids = []
        
        # Normalize skip video IDs (extract IDs from URLs if needed)
        skip_video_ids = [self._extract_video_id(vid) for vid in skip_video_ids]
        skip_video_ids_set = set(skip_video_ids)
        
        if skip_video_ids:
            logger.info(f"Skipping {len(skip_video_ids)} video(s): {', '.join(skip_video_ids)}")
            print(f"Skipping {len(skip_video_ids)} video(s): {', '.join(skip_video_ids)}\n")

        print(f"Extracting video list from playlist: {playlist_url}")
        videos_info = self.get_playlist_videos(playlist_url)
        total_videos = len(videos_info)

        if total_videos == 0:
            print("No videos found in playlist.", file=sys.stderr)
            return []

        # Filter out videos to skip
        videos_to_process = [v for v in videos_info if self._extract_video_id(v["video_id"]) not in skip_video_ids_set]
        skipped_count = total_videos - len(videos_to_process)
        
        if skipped_count > 0:
            print(f"Skipping {skipped_count} video(s) from playlist.")
        
        print(f"Found {total_videos} videos in playlist ({len(videos_to_process)} to process, {skipped_count} skipped).")
        print(f"Starting transcript fetching...\n")

        for idx, video_info in enumerate(videos_to_process, 1):
            video_id = video_info["video_id"]
            video_title = video_info["title"]
            video_url = video_info["url"]

            # Ensure we have a clean video ID (not a URL)
            video_id = self._extract_video_id(video_id)
            logger.debug(f"Using video ID: {video_id} for video: {video_title}")

            print(f"[{idx}/{len(videos_to_process)}] Fetching transcript for: {video_title}")
            logger.info(f"Processing video {video_id}: {video_title}")

            # Use skip_if_no_en=True to prevent fallback to other languages
            transcript_data, language, error_msg = self.fetch_transcript(
                video_id, languages, skip_if_no_en=True
            )

            if transcript_data:
                video_transcript = VideoTranscript(
                    video_id=video_id,
                    video_title=video_title,
                    video_url=video_url,
                    transcript=transcript_data,
                    language=language,
                    success=True,
                )
                print(f"  ✓ Successfully fetched transcript ({language})")
                self.videos.append(video_transcript)
            else:
                # Skip video if no English transcript available - log error and don't add to results
                error_message = error_msg or "No English transcript available"
                logger.error(
                    f"  Skipping video {video_id} ({video_title}): {error_message}"
                )
                print(f"  ✗ Skipping video (no English subtitles): {error_message}")
                # Don't add to self.videos - video is skipped

            # Save incrementally if requested
            if save_incremental:
                self.save()

        return self.videos

    def save(self):
        """Save transcripts to JSON file."""
        output_data = {
            "fetched_at": datetime.now().isoformat(),
            "total_videos": len(self.videos),
            "successful_transcripts": sum(1 for v in self.videos if v.success),
            "failed_transcripts": sum(1 for v in self.videos if not v.success),
            "videos": [asdict(video) for video in self.videos],
        }

        # Write atomically using a temp file
        temp_file = self.output_file.with_suffix(".tmp")
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(output_data, f, indent=2, ensure_ascii=False)

        temp_file.replace(self.output_file)
        print(f"  Saved to {self.output_file}\n")


def main():
    """Main entry point for the script."""
    parser = argparse.ArgumentParser(
        description="Fetch transcripts for all videos in a YouTube playlist"
    )
    parser.add_argument(
        "playlist_url",
        help="URL of the YouTube playlist",
    )
    parser.add_argument(
        "-o",
        "--output",
        default="playlist_transcripts.json",
        help="Output JSON file path (default: playlist_transcripts.json)",
    )
    parser.add_argument(
        "-l",
        "--languages",
        nargs="+",
        help="Preferred language codes (e.g., en en-US). Will try in order.",
    )
    parser.add_argument(
        "--no-incremental-save",
        action="store_true",
        help="Disable incremental saving (save only at the end)",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Enable verbose logging (debug level)",
    )
    parser.add_argument(
        "-s",
        "--skip",
        "--skip-videos",
        dest="skip_videos",
        nargs="+",
        help="Video IDs to skip (can specify multiple, e.g., --skip VIDEO_ID1 VIDEO_ID2)",
    )

    args = parser.parse_args()

    # Set logging level based on verbose flag
    if args.verbose:
        logger.setLevel(logging.DEBUG)
        logging.getLogger().setLevel(logging.DEBUG)

    fetcher = PlaylistTranscriptFetcher(output_file=args.output)
    fetcher.fetch_playlist_transcripts(
        playlist_url=args.playlist_url,
        languages=args.languages,
        save_incremental=not args.no_incremental_save,
        skip_video_ids=args.skip_videos,
    )

    # Final save if incremental saving was disabled
    if args.no_incremental_save:
        fetcher.save()

    print(f"\nCompleted! Fetched {len(fetcher.videos)} videos.")
    print(
        f"Successful: {sum(1 for v in fetcher.videos if v.success)}, "
        f"Failed: {sum(1 for v in fetcher.videos if not v.success)}"
    )
    print(f"Results saved to: {args.output}")


if __name__ == "__main__":
    main()

