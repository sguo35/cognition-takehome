"""Agent class with grep, ls, and tree tools for file system operations."""

import os
import subprocess
import sys
import asyncio
from pathlib import Path
from typing import List, Dict, Tuple, Optional, Any, Union
import json

try:
    from anthropic import AsyncAnthropic
except ImportError:
    AsyncAnthropic = None


class DataGenAgent:
    """
    An agent that can use grep, ls, and tree tools to analyze files in a directory.
    
    The agent works over multiple turns using an LLM to process prompts and generate
    outputs based on file system operations.
    """

    def __init__(
        self,
        api_key: Optional[str] = None,
        model: str = "claude-sonnet-4-5-20250929",
        base_path: Optional[str] = None,
        max_turns: int = 10,
    ):
        """
        Initialize the DataGenAgent.

        Args:
            api_key: Anthropic API key. If None, will try to get from ANTHROPIC_API_KEY env var.
            model: Anthropic model to use (default: "claude-sonnet-4-5-20250929").
            base_path: Base path for file operations (default: current working directory).
            max_turns: Maximum number of turns for the agent (default: 10).
        """
        if AsyncAnthropic is None:
            raise ImportError(
                "anthropic package is required. Install it with: pip install anthropic"
            )
        
        self.api_key = api_key or os.getenv("ANTHROPIC_API_KEY")
        if not self.api_key:
            raise ValueError(
                "Anthropic API key is required. Provide it as argument or set ANTHROPIC_API_KEY env var."
            )
        
        self.client = AsyncAnthropic(api_key=self.api_key)
        self.model = model
        self.base_path = Path(base_path) if base_path else Path.cwd()
        self.max_turns = max_turns
        self.conversation_history: List[Dict[str, Any]] = []

    def _read_all_files(self, file_path: str) -> Dict[str, str]:
        """
        Read all files in the given path recursively.

        Args:
            file_path: Path to directory or file to read.

        Returns:
            Dictionary mapping file paths to their contents.
        """
        path = Path(file_path)
        if not path.is_absolute():
            path = self.base_path / path
        
        files_content = {}
        
        if path.is_file():
            try:
                with open(path, 'r', encoding='utf-8', errors='ignore') as f:
                    files_content[str(path)] = f.read()
            except Exception as e:
                files_content[str(path)] = f"Error reading file: {e}"
        elif path.is_dir():
            for root, dirs, files in os.walk(path):
                # Skip hidden directories
                dirs[:] = [d for d in dirs if not d.startswith('.')]
                
                for file in files:
                    # Skip hidden files
                    if file.startswith('.'):
                        continue
                    
                    file_path_full = Path(root) / file
                    try:
                        with open(file_path_full, 'r', encoding='utf-8', errors='ignore') as f:
                            files_content[str(file_path_full)] = f.read()
                    except Exception:
                        # Skip binary files or files that can't be read
                        pass
        
        return files_content

    def _tool_grep(self, pattern: str, path: str = None) -> str:
        """
        Execute grep to search for a pattern in files.

        Args:
            pattern: Pattern to search for.
            path: Path to search in (default: base_path).

        Returns:
            Grep output as string.
        """
        search_path = self.base_path if path is None else Path(path)
        if not search_path.is_absolute():
            search_path = self.base_path / search_path
        
        try:
            result = subprocess.run(
                ['grep', '-r', '-n', '--color=never', pattern, str(search_path)],
                capture_output=True,
                text=True,
                timeout=30
            )
            return result.stdout if result.returncode == 0 else result.stderr or "No matches found"
        except subprocess.TimeoutExpired:
            return "Grep operation timed out"
        except Exception as e:
            return f"Error executing grep: {e}"

    def _tool_ls(self, path: str = None) -> str:
        """
        Execute ls to list directory contents.

        Args:
            path: Path to list (default: base_path).

        Returns:
            Directory listing as string.
        """
        list_path = self.base_path if path is None else Path(path)
        if not list_path.is_absolute():
            list_path = self.base_path / list_path
        
        try:
            result = subprocess.run(
                ['ls', '-la', str(list_path)],
                capture_output=True,
                text=True,
                timeout=10
            )
            return result.stdout if result.returncode == 0 else result.stderr or "Error listing directory"
        except subprocess.TimeoutExpired:
            return "Ls operation timed out"
        except Exception as e:
            return f"Error executing ls: {e}"

    def _tool_tree(self, path: str = None, max_depth: int = 3) -> str:
        """
        Execute tree to show directory structure.

        Args:
            path: Path to show tree for (default: base_path).
            max_depth: Maximum depth to show (default: 3).

        Returns:
            Tree output as string.
        """
        tree_path = self.base_path if path is None else Path(path)
        if not tree_path.is_absolute():
            tree_path = self.base_path / tree_path
        
        try:
            result = subprocess.run(
                ['tree', '-L', str(max_depth), '--charset', 'ascii', str(tree_path)],
                capture_output=True,
                text=True,
                timeout=10
            )
            if result.returncode == 0:
                return result.stdout
            else:
                # Fallback to manual tree if tree command not available
                return self._manual_tree(tree_path, max_depth)
        except FileNotFoundError:
            # Fallback to manual tree if tree command not available
            return self._manual_tree(tree_path, max_depth)
        except subprocess.TimeoutExpired:
            return "Tree operation timed out"
        except Exception as e:
            return f"Error executing tree: {e}"

    def _manual_tree(self, path: Path, max_depth: int, current_depth: int = 0) -> str:
        """Manual tree implementation as fallback."""
        if current_depth > max_depth:
            return ""
        
        lines = []
        prefix = "  " * current_depth
        
        if path.is_dir():
            try:
                items = sorted(path.iterdir())
                for i, item in enumerate(items):
                    if item.name.startswith('.'):
                        continue
                    
                    is_last = i == len(items) - 1
                    connector = "└── " if is_last else "├── "
                    lines.append(f"{prefix}{connector}{item.name}")
                    
                    if item.is_dir() and current_depth < max_depth:
                        lines.append(self._manual_tree(item, max_depth, current_depth + 1))
            except PermissionError:
                pass
        
        return "\n".join(lines)

    def _get_tools_schema(self) -> List[Dict[str, Any]]:
        """Get Anthropic tools schema for available tools."""
        return [
            {
                "name": "grep",
                "description": "Search for a pattern in files using grep. Returns matching lines with file paths and line numbers.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "pattern": {
                            "type": "string",
                            "description": "The pattern to search for (regex supported)"
                        },
                        "path": {
                            "type": "string",
                            "description": "Optional path to search in (relative to base_path)"
                        }
                    },
                    "required": ["pattern"]
                }
            },
            {
                "name": "ls",
                "description": "List directory contents using ls command.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Optional path to list (relative to base_path)"
                        }
                    },
                    "required": []
                }
            },
            {
                "name": "tree",
                "description": "Show directory structure using tree command.",
                "input_schema": {
                    "type": "object",
                    "properties": {
                        "path": {
                            "type": "string",
                            "description": "Optional path to show tree for (relative to base_path)"
                        },
                        "max_depth": {
                            "type": "integer",
                            "description": "Maximum depth to show (default: 3)"
                        }
                    },
                    "required": []
                }
            }
        ]

    def _truncate_tool_output(self, output: str, max_length: int = 4000) -> str:
        """
        Truncate tool output to max_length characters and append [truncated] if needed.
        
        Args:
            output: The tool output string to truncate
            max_length: Maximum length before truncation (default: 4000)
        
        Returns:
            Truncated string with [truncated] appended if truncation occurred
        """
        if len(output) <= max_length:
            return output
        
        truncated = output[:max_length]
        return truncated + "[truncated]"

    def _execute_tool(self, tool_name: str, arguments: Dict[str, Any]) -> str:
        """Execute a tool and return its output."""
        if tool_name == "grep":
            result = self._tool_grep(
                pattern=arguments.get("pattern", ""),
                path=arguments.get("path")
            )
        elif tool_name == "ls":
            result = self._tool_ls(path=arguments.get("path"))
        elif tool_name == "tree":
            result = self._tool_tree(
                path=arguments.get("path"),
                max_depth=arguments.get("max_depth", 3)
            )
        else:
            result = f"Unknown tool: {tool_name}"
        
        # Truncate the result before returning
        return self._truncate_tool_output(result)

    async def run(self, prompt: str) -> Tuple[str, List[Dict[str, Any]]]:
        """
        Run the agent with a prompt and file path.

        Args:
            prompt: The prompt/task for the agent.

        Returns:
            Tuple of (final_turn_text, conversation_history).
            conversation_history is a list of dictionaries with 'role' and 'content' keys
            in Anthropic conversation format.
        """
        # Reset conversation history
        self.conversation_history = []
        
        # Create initial system message with file contents
        system_message = f"""You are a helpful agent with access to file system tools (grep, ls, tree).

You can use the following tools:
- grep: Search for patterns in files
- ls: List directory contents
- tree: Show directory structure

If the tool's output is too long, it will be truncated. You should make your query more specific if you need to see the full output.

Work through the user's request step by step, using tools as needed.
When you have completed the task, provide your final answer.

Make sure you provide the relative path to each file that you cite or use to write your response in <file_ref> tags.
For example, if you use a file called "file.py" in the "src" directory, you should write:
<file_ref>src/file.py</file_ref>

If you use a file called "file.py" in the "src/utils" directory, you should write:
<file_ref>src/utils/file.py</file_ref>

You should also provide the relative path of any file you cite code from in <code_ref> tags. Any code you cite should be wrapped in <code_cite> tags. Place the code_ref tag after the code_cite tag.
For example, if you cite code from a file called "file.py" in the "src" directory, you should write:
<code_cite>
# code here
</code_cite>
<code_ref>src/file.py</code_ref>

ANY code citations inside code_cite tags MUST be EXACTLY the same as the code in the file.

The final output (your final turn that doesn't have any tool calls) should be written in the style of a Confluence wiki page or Wikipedia article. You have at most 8 turns to call tools before you must provide your final answer.
Put your article in <article> tags.
"""
        
        self.conversation_history.append({
            "role": "user",
            "content": prompt
        })
        
        # Multi-turn conversation loop
        for turn in range(self.max_turns):
            # Prepare messages for Anthropic API
            # Anthropic expects messages with role and content (string or list of content blocks)
            messages = []
            for msg in self.conversation_history:
                # Convert to Anthropic format
                anthropic_msg = {
                    "role": msg["role"],
                    "content": msg["content"]
                }
                messages.append(anthropic_msg)
            
            # Call Anthropic API (async)
            response = await self.client.messages.create(
                model=self.model,
                max_tokens=16384,
                messages=messages,
                system=system_message,
                tools=self._get_tools_schema()
            )
            
            # Extract content from response
            # Anthropic returns content as a list of blocks (text or tool_use)
            assistant_content: List[Dict[str, Any]] = []
            tool_uses = []
            
            for block in response.content:
                if block.type == "text":
                    # Format text blocks as dictionaries
                    assistant_content.append({
                        "type": "text",
                        "text": block.text
                    })
                elif block.type == "tool_use":
                    tool_uses.append(block)
                    assistant_content.append({
                        "type": "tool_use",
                        "id": block.id,
                        "name": block.name,
                        "input": block.input
                    })
            
            # Build assistant message
            assistant_message = {
                "role": "assistant",
                "content": assistant_content
            }
            
            self.conversation_history.append(assistant_message)
            
            # Check if the model wants to call tools
            if tool_uses:
                # Prepare tool results as user message
                tool_results = []
                for tool_use in tool_uses:
                    tool_name = tool_use.name
                    arguments = tool_use.input
                    
                    # Execute the tool
                    tool_result = self._execute_tool(tool_name, arguments)
                    
                    # Add tool result (Anthropic format)
                    tool_results.append({
                        "type": "tool_result",
                        "tool_use_id": tool_use.id,
                        "content": tool_result
                    })
                
                # Add tool results as user message
                self.conversation_history.append({
                    "role": "user",
                    "content": tool_results
                })
            else:
                # No tool calls, agent is done
                # Extract text from content blocks
                final_text_parts = [
                    item.get("text", "") for item in assistant_content 
                    if isinstance(item, dict) and item.get("type") == "text"
                ]
                final_text = "\n".join(final_text_parts) if final_text_parts else ""
                return final_text, self.conversation_history
        
        # Max turns reached
        # Prompt the agent to give its final answer after running out of turns
        prompt = (
            "You have reached the maximum number of turns allowed. "
            "Please provide your final answer and summary based on all previous context and tool results. "
        )
        # Add explicit prompt to conversation history
        self.conversation_history.append({
            "role": "user",
            "content": prompt
        })
        # Ask the LLM for a final answer (single completion, no tool calls)
        # Don't pass tools parameter to disable tool use
        final_completion = await self.client.messages.create(
            model=self.model,
            max_tokens=16384,
            system=system_message,
            messages=self.conversation_history
        )
        # Extract assistant response text (no tool calls expected)
        assistant_content = []
        for block in final_completion.content:
            if block.type == "text":
                assistant_content.append(block.text)
        final_message = "\n".join(assistant_content) if assistant_content else ""
        # Add the final assistant message to history
        self.conversation_history.append({
            "role": "assistant",
            "content": [{"type": "text", "text": final_message}]
        })
        return final_message, self.conversation_history


def main():
    """Main entry point for command-line usage."""
    import argparse
    
    parser = argparse.ArgumentParser(
        description="Data generation agent with grep, ls, and tree tools"
    )
    parser.add_argument(
        "prompt",
        type=str,
        help="The prompt/task for the agent"
    )
    parser.add_argument(
        "base_path",
        type=str,
        nargs="?",
        default=None,
        help="Base path for file operations (defaults to current working directory if not provided)"
    )
    parser.add_argument(
        "--api-key",
        type=str,
        default=None,
        metavar="KEY",
        help=(
            "Anthropic API key. "
            "Alternatively, set ANTHROPIC_API_KEY environment variable."
        )
    )
    parser.add_argument(
        "--model",
        type=str,
        default="claude-sonnet-4-5-20250929",
        help="Anthropic model to use (default: claude-sonnet-4-5-20250929)"
    )
    parser.add_argument(
        "--max-turns",
        type=int,
        default=10,
        help="Maximum number of turns for the agent (default: 10)"
    )
    parser.add_argument(
        "--output-history",
        type=str,
        default=None,
        metavar="FILE",
        help="Optional JSON file to save the conversation history"
    )
    
    args = parser.parse_args()
    
    try:
        agent = DataGenAgent(
            api_key=args.api_key,
            model=args.model,
            base_path=args.base_path,
            max_turns=args.max_turns
        )
        
        print(f"Running agent with prompt: {args.prompt}")
        print(f"Model: {args.model}")
        print("-" * 60)
        
        final_text, conversation_history = asyncio.run(
            agent.run(
                prompt=args.prompt,
            )
        )
        
        print("\n" + "=" * 60)
        print("FINAL OUTPUT:")
        print("=" * 60)
        print(final_text)
        print("=" * 60)
        
        if args.output_history:
            import json
            with open(args.output_history, 'w', encoding='utf-8') as f:
                json.dump(conversation_history, f, indent=2, ensure_ascii=False)
            print(f"\nConversation history saved to: {args.output_history}")
        
    except ValueError as e:
        print(f"Error: {e}", file=sys.stderr)
        sys.exit(1)
    except Exception as e:
        print(f"Unexpected error: {e}", file=sys.stderr)
        import traceback
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()

