# GitHub PR Scraper

A Python scraper for fetching and storing GitHub Pull Request data from the Django repository (or any GitHub repository).

## Features

- Fetches merged pull requests from GitHub repositories
- Stores PR title, description, link, code changes (full diff), author, and timestamps
- Supports limiting to the X most recent merged PRs
- Saves data to JSON format
- Uses GitHub API with optional authentication for higher rate limits
- Fetches complete diffs using multiple strategies (compare API, PR diff endpoint, patch URL)
- Includes git commands to manually fetch diffs if API fails

## Installation

1. Install dependencies:
```bash
pip install -r requirements.txt
```

## Usage

### Basic Usage

Fetch the 10 most recent merged PRs (default):
```bash
python -m src.github_issue_scraper.scraper
```

### Command Line Options

```bash
python -m src.github_issue_scraper.scraper --help
```

Options:
- `--limit N`: Number of most recent merged PRs to fetch (default: 10)
- `--output FILE`: Output JSON file path (default: `pr_data.json`)
- `--token TOKEN`: GitHub personal access token for authentication (recommended for higher rate limits)
- `--no-auth`: Disable authentication even if GITHUB_TOKEN env var is set
- `--resume FILE`: Resume from existing JSON file. Skips already-fetched PRs and continues until limit is reached
- `--no-incremental-save`: Disable incremental saving (save only at the end instead of after each PR)
- `--owner OWNER`: Repository owner (default: `django`)
- `--repo REPO`: Repository name (default: `django`)

### Examples

Fetch 50 most recent merged PRs:
```bash
python -m src.github_issue_scraper.scraper --limit 50
```

Use a custom output file:
```bash
python -m src.github_issue_scraper.scraper --output django_prs.json --limit 20
```

### Authentication Options

The scraper supports GitHub authentication via personal access token, which is **highly recommended** for higher rate limits:

**Option 1: Use environment variable (recommended)**
```bash
export GITHUB_TOKEN=your_token_here
python -m src.github_issue_scraper.scraper --limit 100
```

**Option 2: Pass token via command line**
```bash
python -m src.github_issue_scraper.scraper --token your_token_here --limit 100
```

**Option 3: Disable authentication (if needed)**
```bash
python -m src.github_issue_scraper.scraper --no-auth --limit 10
```

Scrape a different repository:
```bash
python -m src.github_issue_scraper.scraper --owner microsoft --repo vscode --limit 25
```

### Resume Support

The scraper supports resuming from an existing JSON file, which is useful if the script is interrupted:

**Resume from existing file:**
```bash
python -m src.github_issue_scraper.scraper --resume pr_data.json --limit 100
```

This will:
- Load existing PRs from `pr_data.json`
- Skip PRs that are already in the file
- Continue fetching until you have 100 total PRs
- Save incrementally after each PR (so progress is preserved if interrupted again)

**Incremental Saving:**

By default, the scraper saves after each PR is fetched. This means:
- If the script is interrupted, you won't lose progress
- You can resume from the same file
- The file is updated atomically (using a temp file) to prevent corruption

To disable incremental saving (save only at the end):
```bash
python -m src.github_issue_scraper.scraper --no-incremental-save --limit 50
```

## GitHub Token

While not required, using a GitHub personal access token is recommended because:
- Unauthenticated requests are limited to 60 requests per hour
- Authenticated requests are limited to 5,000 requests per hour

To create a token:
1. Go to https://github.com/settings/tokens
2. Click "Generate new token (classic)"
3. Select appropriate scopes (at minimum, `public_repo` for public repositories)
4. Copy the token and use it with `--token` or set it as `GITHUB_TOKEN` environment variable

## Output Format

The scraper generates a JSON file with the following structure:

```json
{
  "scraped_at": "2025-01-27T12:00:00",
  "repository": "django/django",
  "total_prs": 10,
  "pull_requests": [
    {
      "title": "PR Title",
      "description": "PR description/body",
      "link": "https://github.com/django/django/pull/12345",
      "pr_number": 12345,
      "merged_at": "2025-01-26T10:00:00Z",
      "code_changes": "diff --git a/file.py b/file.py\n...",
      "author": "username",
      "created_at": "2025-01-25T08:00:00Z",
      "git_diff_command": "curl -L https://github.com/django/django/pull/12345.patch"
    }
  ]
}
```

## Programmatic Usage

You can also use the scraper as a Python module:

```python
from src.github_issue_scraper.scraper import GitHubPRScraper

scraper = GitHubPRScraper(
    owner="django",
    repo="django",
    token="your_token_here",  # optional
    output_file="pr_data.json"
)

# Fetch 20 most recent merged PRs
prs = scraper.scrape(limit=20)

# Access individual PRs
for pr in prs:
    print(f"PR #{pr.pr_number}: {pr.title}")
    print(f"Link: {pr.link}")
    print(f"Code changes length: {len(pr.code_changes)} bytes")
```

## Requirements

- Python 3.7+
- `requests` library (see `requirements.txt`)

## Notes

- The scraper only fetches **merged** pull requests (not just closed ones)
- PRs are sorted by merge date (most recently merged first)
- Code changes are fetched as unified diff format using multiple strategies:
  1. GitHub Compare API (base...head) - most reliable for complete diffs
  2. PR diff endpoint - fallback option
  3. Patch URL - alternative fallback
  4. Git command - provided if API methods fail
- Each PR includes a `git_diff_command` field with instructions to manually fetch the diff
- Large diffs may take some time to fetch
- The diff contains the actual code changes in standard unified diff format
- **Incremental saving**: By default, the scraper saves after each PR is fetched, allowing safe resumption if interrupted
- **Resume support**: Use `--resume` to continue from an existing JSON file, skipping already-fetched PRs

