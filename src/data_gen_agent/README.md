# Data Generation Agent

An agent that can use grep, ls, and tree tools to analyze files and directories, working over multiple turns with an LLM.

## Installation

```bash
pip install -r requirements.txt
```

## Usage

### Python API

```python
from src.data_gen_agent import DataGenAgent

# Initialize the agent
agent = DataGenAgent(
    api_key="your-anthropic-api-key",  # Or set ANTHROPIC_API_KEY env var
    model="claude-sonnet-4-5-20250929",  # Optional, defaults to "claude-sonnet-4-5-20250929"
    base_path="/path/to/base",  # Optional, defaults to current directory
    max_turns=10  # Optional, defaults to 10
)

# Run the agent with a prompt and file path (async)
import asyncio

final_text, conversation_history = asyncio.run(
    agent.run(
        prompt="Analyze the code structure and find all function definitions",
        file_path="./src"
    )
)

# final_text: The text from the final turn
# conversation_history: List of messages in Anthropic conversation format
```

### Command Line

You can also run the agent directly from the command line:

```bash
# Basic usage
python -m src.data_gen_agent.agent "Your prompt here" "./path/to/analyze"

# With API key
python -m src.data_gen_agent.agent "Your prompt" "./src" --api-key "your-key"

# With all options
python -m src.data_gen_agent.agent \
    "Analyze the code structure" \
    "./src" \
    --api-key "your-key" \
    --model "claude-3-5-sonnet-20241022" \
    --base-path "/path/to/base" \
    --max-turns 15 \
    --output-history "conversation.json"

# Using environment variable for API key
export ANTHROPIC_API_KEY="your-key"
python -m src.data_gen_agent.agent "Your prompt" "./src"
```

#### Command Line Arguments

- `prompt` (required): The prompt/task for the agent
- `file_path` (required): Path to directory or file to analyze
- `--api-key KEY`: Anthropic API key (or set ANTHROPIC_API_KEY env var)
- `--model MODEL`: Anthropic model to use (default: "claude-3-5-sonnet-20241022")
- `--base-path PATH`: Base path for file operations (default: current directory)
- `--max-turns N`: Maximum number of turns (default: 10)
- `--output-history FILE`: Optional JSON file to save conversation history

## Features

- **grep tool**: Search for patterns in files recursively
- **ls tool**: List directory contents
- **tree tool**: Show directory structure (with fallback if tree command not available)
- **Multi-turn conversations**: Agent can work over multiple turns to complete tasks
- **File reading**: Automatically reads all files in the given path
- **Anthropic integration**: Uses Anthropic API with tool use for tool calling

## Tools

The agent has access to three tools:

1. **grep(pattern, path=None)**: Search for a pattern in files
2. **ls(path=None)**: List directory contents
3. **tree(path=None, max_depth=3)**: Show directory structure

## Return Format

The `run()` method returns a tuple:
- `final_text`: The text content from the final assistant turn
- `conversation_history`: List of message dictionaries in Anthropic conversation format, including:
  - User messages (with string content or tool_result content blocks)
  - Assistant messages (with text or tool_use content blocks)

