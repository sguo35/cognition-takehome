"""GitHub Pull Request scraper for Django repository."""

import json
import os
from dataclasses import dataclass, asdict
from datetime import datetime
from typing import List, Optional, Tuple

import requests


@dataclass
class PullRequest:
    """Data class representing a GitHub Pull Request."""

    title: str
    description: str
    link: str
    pr_number: int
    merged_at: Optional[str]
    code_changes: str
    author: str
    created_at: str
    git_diff_command: Optional[str] = None

    def to_dict(self) -> dict:
        """Convert to dictionary for JSON serialization."""
        return asdict(self)


class GitHubPRScraper:
    """Scraper for GitHub Pull Requests."""

    def __init__(
        self,
        owner: str = "django",
        repo: str = "django",
        token: Optional[str] = None,
        output_file: str = "pr_data.json",
        use_env_token: bool = True,
    ):
        """
        Initialize the GitHub PR scraper.

        Args:
            owner: GitHub repository owner (default: "django")
            repo: GitHub repository name (default: "django")
            token: GitHub personal access token (optional, but recommended for rate limits)
            output_file: Path to output JSON file (default: "pr_data.json")
            use_env_token: Whether to use GITHUB_TOKEN from environment if token is None (default: True)
        """
        self.owner = owner
        self.repo = repo
        self.token = token if token is not None else (os.getenv("GITHUB_TOKEN") if use_env_token else None)
        self.output_file = output_file
        self.base_url = "https://api.github.com"
        self.session = requests.Session()

        if self.token:
            # GitHub API accepts both "token" and "Bearer" for PATs
            # Using "token" format for personal access tokens
            self.session.headers.update({"Authorization": f"token {self.token}"})

        self.session.headers.update(
            {
                "Accept": "application/vnd.github.v3+json",
                "User-Agent": "GitHubPRScraper/1.0",
            }
        )

    def _make_request(self, url: str, params: Optional[dict] = None) -> dict:
        """
        Make a request to the GitHub API.

        Args:
            url: API endpoint URL
            params: Optional query parameters

        Returns:
            JSON response as dictionary

        Raises:
            requests.HTTPError: If the request fails
        """
        response = self.session.get(url, params=params)
        response.raise_for_status()
        return response.json()

    def fetch_merged_prs(
        self, limit: int = 10, skip_pr_numbers: Optional[set] = None
    ) -> List[PullRequest]:
        """
        Fetch the most recent merged pull requests.

        Args:
            limit: Maximum number of PRs to fetch
            skip_pr_numbers: Set of PR numbers to skip (for resume functionality)

        Returns:
            List of PullRequest objects sorted by merge date (most recent first)
        """
        if skip_pr_numbers is None:
            skip_pr_numbers = set()

        prs = []
        page = 1
        per_page = 100  # GitHub API max is 100 per page
        # Fetch more pages to ensure we get enough merged PRs
        max_pages = max(10, (limit // 50) + 1)

        url = f"{self.base_url}/repos/{self.owner}/{self.repo}/pulls"

        while len(prs) < limit * 2 and page <= max_pages:
            params = {
                "state": "closed",
                "sort": "updated",
                "direction": "desc",
                "per_page": per_page,
                "page": page,
            }

            response_data = self._make_request(url, params=params)

            if not response_data:
                break

            for pr_data in response_data:
                pr_number = pr_data.get("number")
                # Skip if already fetched
                if pr_number in skip_pr_numbers:
                    continue

                # Check if PR is merged (not just closed)
                if pr_data.get("merged_at"):
                    pr = self._parse_pr(pr_data)
                    prs.append(pr)

            if len(response_data) < per_page:
                break

            page += 1

        # Sort by merged_at date (most recent first) and return top N
        prs.sort(key=lambda x: x.merged_at or "", reverse=True)
        return prs[:limit]

    def _parse_pr(self, pr_data: dict) -> PullRequest:
        """
        Parse PR data from GitHub API response.

        Args:
            pr_data: PR data from GitHub API

        Returns:
            PullRequest object
        """
        pr_number = pr_data["number"]
        title = pr_data["title"]
        description = pr_data.get("body") or ""
        link = pr_data["html_url"]
        merged_at = pr_data.get("merged_at")
        created_at = pr_data.get("created_at", "")
        author = pr_data.get("user", {}).get("login", "unknown")

        # Fetch the diff/patch for code changes
        # Use merge_commit_sha if available for more accurate diff
        merge_commit_sha = pr_data.get("merge_commit_sha")
        base_sha = pr_data.get("base", {}).get("sha")
        head_sha = pr_data.get("head", {}).get("sha")
        
        code_changes, git_command = self._fetch_pr_diff(
            pr_number, merge_commit_sha=merge_commit_sha, base_sha=base_sha, head_sha=head_sha
        )

        return PullRequest(
            title=title,
            description=description,
            link=link,
            pr_number=pr_number,
            merged_at=merged_at,
            code_changes=code_changes,
            author=author,
            created_at=created_at,
            git_diff_command=git_command,
        )

    def _fetch_pr_diff(
        self,
        pr_number: int,
        merge_commit_sha: Optional[str] = None,
        base_sha: Optional[str] = None,
        head_sha: Optional[str] = None,
    ) -> Tuple[str, Optional[str]]:
        """
        Fetch the diff/patch for a pull request.

        Uses multiple strategies to get the complete diff:
        1. Try to get diff via compare API (base...head) for full diff
        2. Fallback to PR diff endpoint
        3. Try patch URL from PR data
        4. Always provide git command as fallback option

        Args:
            pr_number: Pull request number
            merge_commit_sha: Merge commit SHA if available
            base_sha: Base branch SHA
            head_sha: Head branch SHA

        Returns:
            Tuple of (diff content as string, git command string)
        """
        git_command = self._get_git_diff_command(pr_number, base_sha, head_sha)

        # Strategy 1: Use compare API for full diff (most reliable)
        if base_sha and head_sha:
            try:
                compare_url = (
                    f"{self.base_url}/repos/{self.owner}/{self.repo}/compare/"
                    f"{base_sha}...{head_sha}"
                )
                headers = {"Accept": "application/vnd.github.v3.diff"}
                response = self.session.get(compare_url, headers=headers)
                if response.status_code == 200:
                    diff_content = response.text
                    if diff_content and len(diff_content) > 100:  # Ensure we got actual content
                        return diff_content, git_command
            except Exception as e:
                print(f"Warning: Compare API failed for PR #{pr_number}: {e}")

        # Strategy 2: Use PR diff endpoint
        url = f"{self.base_url}/repos/{self.owner}/{self.repo}/pulls/{pr_number}"
        headers = {"Accept": "application/vnd.github.v3.diff"}
        response = self.session.get(url, headers=headers)

        if response.status_code == 200:
            diff_content = response.text
            if diff_content:
                return diff_content, git_command

        # Strategy 3: Try patch URL from PR data
        try:
            pr_data = self._make_request(url)
            patch_url = pr_data.get("patch_url")
            if patch_url:
                patch_response = requests.get(patch_url)
                if patch_response.status_code == 200:
                    return patch_response.text, git_command
        except Exception:
            pass

        # Strategy 4: Return error message with git command
        return (
            f"Unable to fetch diff via API for PR #{pr_number}.\n"
            f"To fetch the diff manually, use:\n{git_command}",
            git_command,
        )

    def _get_git_diff_command(
        self, pr_number: int, base_sha: Optional[str] = None, head_sha: Optional[str] = None
    ) -> str:
        """
        Generate git command to fetch PR diff.

        Args:
            pr_number: Pull request number
            base_sha: Base branch SHA
            head_sha: Head branch SHA

        Returns:
            Git diff command string
        """
        if base_sha and head_sha:
            return f"git diff {base_sha}..{head_sha}"
        else:
            return f"curl -L https://github.com/{self.owner}/{self.repo}/pull/{pr_number}.patch"

    def load_existing_prs(self, file_path: str) -> Tuple[List[PullRequest], set]:
        """
        Load existing PRs from a JSON file.

        Args:
            file_path: Path to JSON file

        Returns:
            Tuple of (list of existing PullRequest objects, set of PR numbers)
        """
        if not os.path.exists(file_path):
            return [], set()

        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
                prs_data = data.get("pull_requests", [])
                existing_prs = [
                    PullRequest(
                        title=pr.get("title", ""),
                        description=pr.get("description", ""),
                        link=pr.get("link", ""),
                        pr_number=pr.get("pr_number", 0),
                        merged_at=pr.get("merged_at"),
                        code_changes=pr.get("code_changes", ""),
                        author=pr.get("author", ""),
                        created_at=pr.get("created_at", ""),
                        git_diff_command=pr.get("git_diff_command"),
                    )
                    for pr in prs_data
                ]
                pr_numbers = {pr.pr_number for pr in existing_prs}
                return existing_prs, pr_numbers
        except Exception as e:
            print(f"Warning: Could not load existing PRs from {file_path}: {e}")
            return [], set()

    def scrape(
        self, limit: int = 10, resume_from: Optional[str] = None, incremental_save: bool = True
    ) -> List[PullRequest]:
        """
        Scrape merged pull requests and save to file.

        Args:
            limit: Maximum number of PRs to fetch
            resume_from: Path to JSON file to resume from (optional)
            incremental_save: Whether to save after each PR (default: True)

        Returns:
            List of PullRequest objects
        """
        existing_prs = []
        skip_pr_numbers = set()

        if resume_from:
            print(f"Resuming from {resume_from}...")
            existing_prs, skip_pr_numbers = self.load_existing_prs(resume_from)
            print(f"Found {len(existing_prs)} existing PRs, will skip those")
            # Use the resume file as output file
            self.output_file = resume_from

        remaining_limit = limit - len(existing_prs)
        if remaining_limit <= 0:
            print(f"Already have {len(existing_prs)} PRs, which meets the limit of {limit}")
            return existing_prs[:limit]

        print(
            f"Fetching {remaining_limit} more merged PRs from {self.owner}/{self.repo} "
            f"(total target: {limit})..."
        )

        all_prs = existing_prs.copy()
        
        if incremental_save:
            # Fetch and save incrementally
            prs_fetched = 0
            page = 1
            per_page = 100
            max_pages = max(10, (remaining_limit // 50) + 1)
            url = f"{self.base_url}/repos/{self.owner}/{self.repo}/pulls"

            while prs_fetched < remaining_limit and page <= max_pages:
                params = {
                    "state": "closed",
                    "sort": "updated",
                    "direction": "desc",
                    "per_page": per_page,
                    "page": page,
                }

                response_data = self._make_request(url, params=params)
                if not response_data:
                    break

                for pr_data in response_data:
                    if prs_fetched >= remaining_limit:
                        break

                    pr_number = pr_data.get("number")
                    if pr_number in skip_pr_numbers:
                        continue

                    if pr_data.get("merged_at"):
                        pr = self._parse_pr(pr_data)
                        all_prs.append(pr)
                        prs_fetched += 1
                        # Save after each PR
                        self.save_to_file(all_prs)
                        print(f"Fetched and saved PR #{pr_number} ({prs_fetched}/{remaining_limit})")

                if len(response_data) < per_page:
                    break
                page += 1

            # Sort by merged_at date (most recent first)
            all_prs.sort(key=lambda x: x.merged_at or "", reverse=True)
        else:
            # Fetch all at once, then save
            new_prs = self.fetch_merged_prs(limit=remaining_limit, skip_pr_numbers=skip_pr_numbers)
            print(f"Successfully fetched {len(new_prs)} new PRs")
            all_prs.extend(new_prs)
            # Sort by merged_at date (most recent first)
            all_prs.sort(key=lambda x: x.merged_at or "", reverse=True)
            self.save_to_file(all_prs)

        return all_prs[:limit]

    def save_to_file(self, prs: List[PullRequest]) -> None:
        """
        Save PRs to JSON file.

        Args:
            prs: List of PullRequest objects
        """
        data = {
            "scraped_at": datetime.now().isoformat(),
            "repository": f"{self.owner}/{self.repo}",
            "total_prs": len(prs),
            "pull_requests": [pr.to_dict() for pr in prs],
        }

        # Write atomically by writing to temp file first, then renaming
        temp_file = f"{self.output_file}.tmp"
        with open(temp_file, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2, ensure_ascii=False)
        
        # Atomic rename
        os.replace(temp_file, self.output_file)


def main():
    """Main entry point for the scraper."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Scrape GitHub pull requests from django/django repository"
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=10,
        help="Number of most recent merged PRs to fetch (default: 10)",
    )
    parser.add_argument(
        "--output",
        type=str,
        default="pr_data.json",
        help="Output JSON file path (default: pr_data.json)",
    )
    parser.add_argument(
        "--token",
        type=str,
        default=None,
        metavar="TOKEN",
        help=(
            "GitHub personal access token for authentication (recommended for higher rate limits). "
            "Alternatively, set GITHUB_TOKEN environment variable. "
            "Create a token at: https://github.com/settings/tokens"
        ),
    )
    parser.add_argument(
        "--no-auth",
        action="store_true",
        help="Disable authentication even if GITHUB_TOKEN env var is set",
    )
    parser.add_argument(
        "--resume",
        type=str,
        default=None,
        metavar="FILE",
        help="Resume from existing JSON file. Will skip already-fetched PRs and continue until limit is reached.",
    )
    parser.add_argument(
        "--no-incremental-save",
        action="store_true",
        help="Disable incremental saving (save only at the end instead of after each PR)",
    )
    parser.add_argument(
        "--owner",
        type=str,
        default="django",
        help="Repository owner (default: django)",
    )
    parser.add_argument(
        "--repo",
        type=str,
        default="django",
        help="Repository name (default: django)",
    )

    args = parser.parse_args()

    scraper = GitHubPRScraper(
        owner=args.owner,
        repo=args.repo,
        token=args.token,
        output_file=args.output,
        use_env_token=not args.no_auth,
    )

    # Print authentication status
    if scraper.token:
        print("Using GitHub authentication (token provided)")
    elif os.getenv("GITHUB_TOKEN") and not args.no_auth:
        print("Using GitHub authentication (GITHUB_TOKEN env var)")
    else:
        print(
            "Warning: No authentication token provided. "
            "Rate limit: 60 requests/hour. "
            "Use --token or set GITHUB_TOKEN env var for 5,000 requests/hour."
        )

    try:
        scraper.scrape(
            limit=args.limit,
            resume_from=args.resume,
            incremental_save=not args.no_incremental_save,
        )
    except requests.HTTPError as e:
        print(f"Error fetching PRs: {e}")
        if e.response.status_code == 403:
            print(
                "Rate limit exceeded. Consider using a GitHub token: "
                "https://github.com/settings/tokens"
            )
        raise
    except Exception as e:
        print(f"Unexpected error: {e}")
        raise


if __name__ == "__main__":
    main()

