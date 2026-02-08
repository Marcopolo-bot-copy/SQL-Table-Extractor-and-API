# SQL Table Extractor and API

This project processes XML files to extract SQL-related data, generates database schemas, and provides an API for interacting with the extracted data.

## Features

- Extracts SQL-related questions and answers from XML files.
- Identifies and processes tables in various formats (ASCII, Markdown, SQL `CREATE TABLE`).
- Generates SQL `CREATE TABLE` statements based on extracted data.
- Provides a FastAPI-based API for querying and generating database schemas.
- Includes interactive console mode for processing questions.

## Requirements

- Python 3.x
- Libraries:
  - `tqdm`
  - `fastapi`
  - `pydantic`
  - `openai`
  - `uvicorn`
  - `requests`

## Installation

1. Clone the repository:
   ```bash
   git clone https://github.com/your-username/your-repo.git