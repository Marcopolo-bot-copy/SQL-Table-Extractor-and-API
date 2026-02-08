# SQL Table Extractor and API

A Python tool that extracts SQL-related questions and table structures from StackOverflow data dumps, and provides a FastAPI-based API for generating SQL database schemas using OpenAI's language models.

## Features

- **XML Parsing**: Parses StackOverflow `Posts.xml` data dumps and filters SQL-tagged questions with their answers
- **Table Extraction**: Detects and extracts table structures from multiple formats (ASCII tables, Markdown tables, `CREATE TABLE` statements)
- **Schema Generation API**: FastAPI endpoint that uses OpenAI (o3-mini) to generate SQL `CREATE TABLE` schemas from extracted questions
- **Interactive Mode**: Console-based interface for processing random or all questions in batch

## Requirements

- Python 3.8+
- Dependencies:
  - `fastapi`
  - `uvicorn`
  - `openai`
  - `pydantic`
  - `tqdm`
  - `requests`

## Installation

```bash
pip install fastapi uvicorn openai pydantic tqdm requests
```

## Usage

### 1. Extract SQL questions from StackOverflow data dump

Place `Posts.xml` (from a StackOverflow data dump) in the project directory and uncomment `load()` in `main.py`:

```python
if __name__ == "__main__":
    load()
```

This produces `ext_sql.json` with filtered SQL questions and answers.

### 2. Extract table structures

Uncomment `process_questions()` to extract table definitions into `table.txt`.

### 3. Run the API and interactive mode

```bash
python main.py
```

This starts:
- A **FastAPI server** on `http://127.0.0.1:8000`
- An **interactive console** with options:
  - `1` - Generate a set number of random questions with AI-generated schemas
  - `2` - Process all questions from the input JSON
  - `q` - Quit

### API Endpoint

**POST** `/process-random-question`

Returns a JSON object with:
- `id` - Question ID
- `question` - Original question text
- `kvoeficient` - Quality coefficient (1 = valid schema generated, 0 = not)
- `odpoved` - Generated SQL schema

## Project Structure

```
.
├── main.py              # Main application
├── Posts.xml            # Input StackOverflow data dump (not included)
├── ext_sql.json         # Extracted SQL questions (generated)
├── otazky.json          # Questions for API processing
├── table.txt            # Extracted table structures (generated)
├── questions_output.json # Output questions (generated)
├── answers.json         # Output answers (generated)
└── README.md
```

## Configuration

Set your OpenAI API key as an environment variable:

```bash
export OPENAI_API_KEY="your-api-key-here"
```

## License

This project is part of a bachelor's thesis.
