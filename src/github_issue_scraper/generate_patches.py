"""Script to extract git diff commands from pr_data.json and generate patch files."""

import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import Optional
from urllib.parse import urlparse

import requests


def load_pr_data(json_path: str) -> list:
    """
    Load PR data from JSON file.

    Args:
        json_path: Path to pr_data.json file

    Returns:
        List of PR dictionaries
    """
    with open(json_path, "r", encoding="utf-8") as f:
        data = json.load(f)
        return data.get("pull_requests", [])


def extract_shas_from_git_command(git_command: str) -> Optional[tuple]:
    """
    Extract base and head SHAs from a git diff command.

    Args:
        git_command: Git command string like "git diff <base>..<head>"

    Returns:
        Tuple of (base_sha, head_sha) or None if parsing fails
    """
    if not git_command.startswith("git diff "):
        return None

    # Remove "git diff " prefix
    diff_part = git_command.replace("git diff ", "").strip()

    # Handle "base..head" format
    if ".." in diff_part:
        parts = diff_part.split("..")
        if len(parts) == 2:
            return (parts[0].strip(), parts[1].strip())

    # Handle "base head" format (space-separated)
    parts = diff_part.split()
    if len(parts) == 2:
        return (parts[0], parts[1])

    return None


def check_commit_exists(sha: str, django_repo_path: str) -> bool:
    """
    Check if a commit exists in the repository.

    Args:
        sha: Commit SHA to check
        django_repo_path: Path to the Django repository

    Returns:
        True if commit exists, False otherwise
    """
    result = subprocess.run(
        ["git", "cat-file", "-e", sha],
        cwd=django_repo_path,
        capture_output=True,
        check=False,
    )
    return result.returncode == 0


def fetch_commits(base_sha: str, head_sha: str, django_repo_path: str) -> bool:
    """
    Fetch commits from the remote repository.

    Args:
        base_sha: Base commit SHA
        head_sha: Head commit SHA
        django_repo_path: Path to the Django repository

    Returns:
        True if fetch was successful, False otherwise
    """
    try:
        # Try fetching specific commits first
        result = subprocess.run(
            ["git", "fetch", "origin", base_sha, head_sha],
            cwd=django_repo_path,
            capture_output=True,
            text=True,
            check=False,
        )
        
        # If that didn't work, try a broader fetch
        if result.returncode != 0:
            # Fetch all refs from origin (this will get commits that might be in PRs)
            result = subprocess.run(
                ["git", "fetch", "origin", "--depth=1000"],
                cwd=django_repo_path,
                capture_output=True,
                text=True,
                check=False,
            )
        
        return result.returncode == 0
    except Exception:
        return False


def generate_patch_from_git_command(
    git_command: str, pr_number: int, django_repo_path: str, output_dir: str, owner: str = "django", repo: str = "django"
) -> bool:
    """
    Generate a patch file by executing a git diff command in the Django repository.

    Args:
        git_command: Git diff command string
        pr_number: PR number for naming the output file
        django_repo_path: Path to the Django repository
        output_dir: Directory to save the patch file
        owner: GitHub repository owner (for fallback)
        repo: GitHub repository name (for fallback)

    Returns:
        True if successful, False otherwise
    """
    shas = extract_shas_from_git_command(git_command)
    if not shas:
        print(f"Warning: Could not parse git command for PR #{pr_number}: {git_command}")
        return False

    base_sha, head_sha = shas

    # Check if commits exist locally, fetch if needed
    base_exists = check_commit_exists(base_sha, django_repo_path)
    head_exists = check_commit_exists(head_sha, django_repo_path)

    if not base_exists or not head_exists:
        print(f"Commits not found locally for PR #{pr_number}, attempting to fetch...")
        fetch_commits(base_sha, head_sha, django_repo_path)
        # Re-check after fetch
        base_exists = check_commit_exists(base_sha, django_repo_path)
        head_exists = check_commit_exists(head_sha, django_repo_path)

    # Try git diff
    try:
        result = subprocess.run(
            ["git", "diff", f"{base_sha}..{head_sha}"],
            cwd=django_repo_path,
            capture_output=True,
            text=True,
            check=False,
        )

        if result.returncode == 0:
            patch_content = result.stdout
            if patch_content.strip():
                # Save patch file
                patch_file = os.path.join(output_dir, f"pr_{pr_number}.patch")
                with open(patch_file, "w", encoding="utf-8") as f:
                    f.write(patch_content)
                print(f"Generated patch for PR #{pr_number}: {patch_file}")
                return True
            else:
                print(f"Warning: Empty diff for PR #{pr_number}")
        else:
            # If git diff failed, try fallback to GitHub patch URL
            error_msg = result.stderr.strip()
            if "Invalid revision range" in error_msg or "fatal:" in error_msg:
                print(
                    f"Warning: git diff failed for PR #{pr_number} "
                    f"({base_sha}..{head_sha}), falling back to GitHub patch URL"
                )
                # Fallback to downloading from GitHub
                patch_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}.patch"
                return download_patch_from_url(patch_url, pr_number, output_dir)
            else:
                print(
                    f"Warning: git diff failed for PR #{pr_number} "
                    f"({base_sha}..{head_sha}): {error_msg}"
                )
                return False

    except Exception as e:
        print(f"Error generating patch for PR #{pr_number}: {e}")
        # Try fallback to GitHub patch URL
        patch_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}.patch"
        print(f"Falling back to GitHub patch URL for PR #{pr_number}")
        return download_patch_from_url(patch_url, pr_number, output_dir)

    return False


def download_patch_from_url(url: str, pr_number: int, output_dir: str) -> bool:
    """
    Download a patch file from a URL (e.g., GitHub patch URL).

    Args:
        url: URL to download patch from
        pr_number: PR number for naming the output file
        output_dir: Directory to save the patch file

    Returns:
        True if successful, False otherwise
    """
    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()

        patch_content = response.text
        if not patch_content.strip():
            print(f"Warning: Empty patch content for PR #{pr_number}")
            return False

        # Save patch file
        patch_file = os.path.join(output_dir, f"pr_{pr_number}.patch")
        with open(patch_file, "w", encoding="utf-8") as f:
            f.write(patch_content)

        print(f"Downloaded patch for PR #{pr_number}: {patch_file}")
        return True

    except Exception as e:
        print(f"Error downloading patch for PR #{pr_number}: {e}")
        return False


def process_pr(pr: dict, django_repo_path: str, output_dir: str, owner: str = "django", repo: str = "django") -> bool:
    """
    Process a single PR and generate its patch file.

    Args:
        pr: PR dictionary from JSON
        django_repo_path: Path to the Django repository
        output_dir: Directory to save the patch file
        owner: GitHub repository owner (for fallback)
        repo: GitHub repository name (for fallback)

    Returns:
        True if successful, False otherwise
    """
    pr_number = pr.get("pr_number")
    git_diff_command = pr.get("git_diff_command")

    if not pr_number:
        print("Warning: PR missing pr_number, skipping")
        return False

    if not git_diff_command:
        print(f"Warning: PR #{pr_number} missing git_diff_command, skipping")
        # Try fallback to GitHub patch URL
        patch_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}.patch"
        print(f"Attempting to download patch from GitHub for PR #{pr_number}")
        return download_patch_from_url(patch_url, pr_number, output_dir)

    # Check if it's a curl command (GitHub patch URL)
    if git_diff_command.startswith("curl"):
        # Extract URL from curl command
        # Format: "curl -L <url>"
        parts = git_diff_command.split()
        url = None
        for i, part in enumerate(parts):
            if part.startswith("http"):
                url = part
                break

        if url:
            return download_patch_from_url(url, pr_number, output_dir)
        else:
            print(f"Warning: Could not extract URL from curl command for PR #{pr_number}")
            # Try fallback to GitHub patch URL
            patch_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}.patch"
            return download_patch_from_url(patch_url, pr_number, output_dir)

    # Otherwise, it should be a git diff command
    elif git_diff_command.startswith("git diff"):
        return generate_patch_from_git_command(
            git_diff_command, pr_number, django_repo_path, output_dir, owner, repo
        )
    else:
        print(
            f"Warning: Unknown git_diff_command format for PR #{pr_number}: "
            f"{git_diff_command}"
        )
        # Try fallback to GitHub patch URL
        patch_url = f"https://github.com/{owner}/{repo}/pull/{pr_number}.patch"
        return download_patch_from_url(patch_url, pr_number, output_dir)


def main():
    """Main entry point for the patch generator."""
    import argparse

    parser = argparse.ArgumentParser(
        description="Extract git diff commands from pr_data.json and generate patch files"
    )
    parser.add_argument(
        "--input",
        type=str,
        default="data/pr_data.json",
        help="Path to input pr_data.json file (default: data/pr_data.json)",
    )
    parser.add_argument(
        "--output-dir",
        type=str,
        default="data/patches",
        help="Directory to save patch files (default: data/patches)",
    )
    parser.add_argument(
        "--django-repo",
        type=str,
        default="django",
        help="Path to Django repository (default: django)",
    )
    parser.add_argument(
        "--pr-number",
        type=int,
        default=None,
        help="Process only a specific PR number (optional)",
    )
    parser.add_argument(
        "--owner",
        type=str,
        default="django",
        help="GitHub repository owner (default: django)",
    )
    parser.add_argument(
        "--repo",
        type=str,
        default="django",
        help="GitHub repository name (default: django)",
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Number of parallel workers for processing PRs (default: 4)",
    )

    args = parser.parse_args()

    # Validate input file
    if not os.path.exists(args.input):
        print(f"Error: Input file not found: {args.input}")
        sys.exit(1)

    # Validate Django repository
    django_repo_path = os.path.abspath(args.django_repo)
    if not os.path.exists(django_repo_path):
        print(f"Error: Django repository not found: {django_repo_path}")
        sys.exit(1)

    git_dir = os.path.join(django_repo_path, ".git")
    if not os.path.exists(git_dir):
        print(f"Error: {django_repo_path} does not appear to be a git repository")
        sys.exit(1)

    # Create output directory if it doesn't exist
    output_dir = os.path.abspath(args.output_dir)
    os.makedirs(output_dir, exist_ok=True)

    # Load PR data
    print(f"Loading PR data from {args.input}...")
    with open(args.input, "r", encoding="utf-8") as f:
        data = json.load(f)
        prs = data.get("pull_requests", [])
        # Extract repository info from JSON if available
        owner = args.owner
        repo = args.repo
        repository = data.get("repository", "")
        if repository and "/" in repository:
            repo_parts = repository.split("/")
            if len(repo_parts) == 2:
                # Override defaults if repository info is in JSON
                if owner == "django" and repo == "django":
                    owner, repo = repo_parts
    print(f"Found {len(prs)} PRs")

    # Filter by PR number if specified
    if args.pr_number:
        prs = [pr for pr in prs if pr.get("pr_number") == args.pr_number]
        if not prs:
            print(f"Error: PR #{args.pr_number} not found in data file")
            sys.exit(1)
        print(f"Processing only PR #{args.pr_number}")

    # Process PRs in parallel
    successful = 0
    failed = 0
    total = len(prs)
    
    print(f"Processing {total} PRs with {args.workers} worker(s)...")
    
    with ThreadPoolExecutor(max_workers=args.workers) as executor:
        # Submit all tasks
        future_to_pr = {
            executor.submit(process_pr, pr, django_repo_path, output_dir, owner, repo): pr
            for pr in prs
        }
        
        # Process completed tasks as they finish
        completed = 0
        for future in as_completed(future_to_pr):
            pr = future_to_pr[future]
            completed += 1
            try:
                result = future.result()
                if result:
                    successful += 1
                else:
                    failed += 1
            except Exception as e:
                pr_number = pr.get("pr_number", "unknown")
                print(f"Error processing PR #{pr_number}: {e}")
                failed += 1
            
            # Print progress
            if completed % 10 == 0 or completed == total:
                print(f"Progress: {completed}/{total} PRs processed ({successful} successful, {failed} failed)")

    print(f"\nSummary: {successful} successful, {failed} failed")
    print(f"Patch files saved to: {output_dir}")


if __name__ == "__main__":
    main()
