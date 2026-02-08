import os
import re
import html
import json
import random
from tqdm import tqdm
import xml.etree.ElementTree as ET
from fastapi import FastAPI
from pydantic import BaseModel
import openai
import uvicorn
import threading
import requests

# Define input and output file names
input_file = 'Posts.xml'
output_file = 'ext_sql.json'
table_file = 'table.txt'
question_file ='otazky.json'

def has_sql_tags(tags_string):
    # Remove | at the start and end and split tags exactly by |
    tags = tags_string.strip('|').split('|')
    # Check if 'sql' is among the tags
    return 'sql' in tags

def remove_invalid_xml_chars(s):
    # Define the invalid XML character ranges
    invalid_xml_chars = [
        (0x00, 0x08),
        (0x0B, 0x0C),
        (0x0E, 0x1F),
        (0x7F, 0x84),
        (0x86, 0x9F),
        (0xFDD0, 0xFDDF),
        (0xFFFE, 0xFFFF),
        (0x1FFFE, 0x1FFFF),
        (0x2FFFE, 0x2FFFF),
        (0x3FFFE, 0x3FFFF),
        (0x4FFFE, 0x4FFFF),
        (0x5FFFE, 0x5FFFF),
        (0x6FFFE, 0x6FFFF),
        (0x7FFFE, 0x7FFFF),
        (0x8FFFE, 0x8FFFF),
        (0x9FFFE, 0x9FFFF),
        (0xAFFFE, 0xAFFFF),
        (0xBFFFE, 0xBFFFF),
        (0xCFFFE, 0xCFFFF),
        (0xDFFFE, 0xDFFFF),
        (0xEFFFE, 0xEFFFF),
        (0xFFFFE, 0xFFFFF),
        (0x10FFFE, 0x10FFFF),
    ]
    # Build a regex pattern to match invalid characters
    invalid_ranges = ["%s-%s" % (chr(low), chr(high)) for (low, high) in invalid_xml_chars if low < 0x110000]
    invalid_chars_re = re.compile(u'[%s]' % u''.join(invalid_ranges))
    return invalid_chars_re.sub('', s)

def load():
    if not os.path.exists(input_file):
        print(f"Input file does not exist: {input_file}")
        return

    file_size = os.path.getsize(input_file)
    data = []

    with open(input_file, 'rb') as f:
        with tqdm(total=file_size, unit='B', unit_scale=True, desc='Processing XML file') as pbar:
            current_question_id = None
            current_question = None

            for event, elem in ET.iterparse(f, events=('end',)):
                if elem.tag == 'row':
                    body_text = elem.attrib.get('Body', '')
                    body_text = html.unescape(body_text)
                    body_text = remove_invalid_xml_chars(body_text)

                    post_type = int(elem.attrib.get('PostTypeId', 0))
                    post_id = int(elem.attrib.get('Id', 0))
                    tags = elem.attrib.get('Tags', '')

                    if post_type == 1:  # Question
                        if has_sql_tags(tags):
                            if current_question is not None:
                                data.append(current_question)
                            current_question = {
                                'id': post_id,
                                'body': body_text.strip(),
                                'answers': []
                            }
                            current_question_id = post_id
                        else:
                            current_question_id = None
                    elif post_type == 2 and current_question_id is not None:  # Answer
                        if current_question is not None:
                            answer = {
                                'question_id': current_question_id,
                                'body': body_text.strip()
                            }
                            current_question['answers'].append(answer)

                    elem.clear()
                pbar.update(f.tell() - pbar.n)

            if current_question is not None:
                data.append(current_question)

    with open(output_file, 'w', encoding='utf-8') as json_file:
        json.dump(data, json_file, ensure_ascii=False, indent=2)

    print(f"Extracted SQL commands and questions have been saved to {output_file}")

def load_questions_from_extract():
    try:
        with open(output_file, 'r', encoding='utf-8') as file:
            questions = json.load(file)
            return questions
    except json.JSONDecodeError as e:
        print(f"Error parsing JSON file: {e}")
        with open('error_log.txt', 'a') as log_file:
            log_file.write(f"JSONDecodeError: {e}\n")
        return []
    except Exception as e:
        print(f"An unexpected error occurred: {e}")
        with open('error_log.txt', 'a') as log_file:
            log_file.write(f"UnexpectedError: {e}\n")
        return []

def load_questions_from_json():
    try:
        with open(output_file, 'r', encoding='utf-8') as file:
            questions = json.load(file)
            return questions
    except json.JSONDecodeError as e:
        print(f"Error parsing JSON file: {e}")
        return []


def guess_data_type(column_name, value):
    column_name = column_name.strip().lower()

    # Guess INT for columns commonly containing IDs or PK
    if "id" in column_name or "pk" in column_name:
        return 'INT'

    # Check value patterns for date, integer, float, or text
    value = value.strip().lower()
    if re.match(r'^\d{4}-\d{2}-\d{2}$', value):  # Date
        return 'DATE'
    elif re.match(r'^\d+$', value):  # Integer
        return 'INT'
    elif re.match(r'^\d+\.\d+$', value):  # Float
        return 'FLOAT'
    else:
        return 'VARCHAR'


def extract_ascii_table_columns(lines):
    header_line = lines[0]
    example_line = lines[1]

    # Split columns based on more than two spaces between them
    column_names = [col.strip() for col in re.split(r'\s{2,}', header_line) if col.strip()]
    example_values = [val.strip() for val in re.split(r'\s{2,}', example_line) if val.strip()]

    columns = []
    for col_name, example_value in zip(column_names, example_values):
        # Check for irrelevant rows and skip them
        if col_name and not any(char in col_name for char in ['--', '+', '|', 'declare']):
            data_type = guess_data_type(col_name, example_value)
            columns.append((col_name, data_type))
    return columns


def extract_tables_from_text(text):
    """
    Extract tables from text in various formats.
    """
    tables = []

    # Patterns to identify different table formats
    ascii_table_pattern = re.compile(
        r'(?P<name>\w+_table)\n[-\s]+\n(?P<columns>[\s\S]+?)\n[-\s]+', re.DOTALL
    )
    markdown_table_pattern = re.compile(
        r'\|(?P<header>[^\n]+)\|\n\|[-| ]+\|\n(?P<rows>(?:\|[^\n]+\|\n?)+)', re.DOTALL
    )
    create_table_pattern = re.compile(
        r'CREATE\s+TABLE\s+(?P<name>\w+)\s*\((?P<columns>[\s\S]+?)\);', re.DOTALL
    )

    # Extract ASCII-style tables
    for match in ascii_table_pattern.finditer(text):
        table_name = match.group('name')
        columns_text = match.group('columns').strip().splitlines()
        if len(columns_text) >= 2:
            columns = extract_ascii_table_columns(columns_text[:2])  # Use first two lines
            tables.append((table_name, columns))

    # Extract Markdown-style tables
    for match in markdown_table_pattern.finditer(text):
        header = match.group('header').strip()
        rows = match.group('rows').strip().splitlines()
        columns = extract_ascii_table_columns([header] + rows[:1])  # Use header and one example row
        tables.append(("Markdown_Table", columns))

    # Extract CREATE TABLE syntax
    for match in create_table_pattern.finditer(text):
        table_name = match.group('name')
        columns_text = match.group('columns').strip().split(',')
        columns = []
        for column in columns_text:
            parts = column.strip().split()
            if len(parts) >= 2:
                col_name = parts[0]
                col_type = parts[1].upper()
                columns.append((col_name, col_type))
        tables.append((table_name, columns))

    return tables

def process_questions():
    questions = load_questions_from_json()

    table_counter = 0  # Inicializace čítače tabulek

    with open(table_file, 'w', encoding='utf-8') as f_out:
        for question in questions:
            body = question.get('body', '')
            tables = extract_tables_from_text(body)
            if tables:
                f_out.write(f"Question ID: {question['id']}\n")
                table_counter += 1  # Zvýšení čítače pro každou tabulku
                for table_name, columns in tables:
                    f_out.write(f"Table: {table_name}\n")
                    for col_name, col_type in columns:
                        # Vyloučení nepodstatných řádků a výpis pouze strukturovaných sloupců
                        if col_name and col_type != 'VARCHAR' or ' ' not in col_name:
                            f_out.write(f"  Column: {col_name}, Type: {col_type}\n")
                f_out.write("\n")
            else:
                print(f"No tables found in Question ID: {question['id']}")

    print(f"Table extraction complete. Results saved to {table_file}.")
    print(f"Total number of tables extracted: {table_counter}")  # Výpis celkového počtu tabulek


def pick_random_question_to_work():
    try:
        questions = load_questions_from_json()  # Načte otázky z ext_sql.json
        if not questions:
            print("No questions found in the file.")
            return

        random_question = random.choice(questions)  # Náhodný výběr otázky
        print("Randomly Selected Question:")
        print(f"ID: {random_question['id']}")
        print(f"Body: {random_question['body']}")
    except Exception as e:
        print(f"An error occurred while selecting a random question: {e}")


openai.api_key = os.getenv("OPENAI_API_KEY",
                           "YOUR_OPENAI_API_KEY")

# FastAPI aplikace
app = FastAPI()


# Model pro API výstupní data – obsahuje i pole "question"
class OutputData(BaseModel):
    id: int
    question: str
    kvoeficient: float
    odpoved: str


# Funkce pro načtení otázek ze souboru JSON
def load_questions_from_json():
    try:
        with open(question_file, 'r', encoding='utf-8') as file:
            return json.load(file)
    except Exception as e:
        print(f"Error loading questions: {e}")
        return []


# Funkce pro načtení pouze relevantních tabulek podle ID otázky
def load_relevant_tables(question_id: int) -> str:
    try:
        with open(table_file, "r", encoding="utf-8") as file:
            lines = file.readlines()
        relevant_tables = []
        capture = False  # Příznak pro sběr řádků
        for line in lines:
            if f"Question ID: {question_id}" in line:
                capture = True
                continue
            elif "Question ID:" in line:
                break
            if capture:
                relevant_tables.append(line.strip())
        return "\n".join(relevant_tables) if relevant_tables else "No relevant table definitions available."
    except FileNotFoundError:
        return "No additional table definitions available."


# Funkce pro výběr náhodné otázky
def pick_random_question():
    questions = load_questions_from_json()
    if not questions:
        return None
    return random.choice(questions)


# Pomocná funkce, která odpovídá na danou otázku – dříve "process_question"
def answer_question(question: dict) -> dict:
    # Pokud klíč "body" neexistuje, použijeme hodnotu z "question" nebo defaultní text
    question_text = question.get("body", question.get("question", None))
    if question_text is None:
        print(f"⚠️ Warning: Question with id {question.get('id')} does not contain text.")
        # Můžete rozhodnout, zda přeskočit tuto otázku:
        return {
            "id": question.get("id", -1),
            "question": "Missing question text",
            "kvoeficient": 0,
            "odpoved": "⚠️ No valid schema generated."
        }

    # Načteme relevantní tabulky pro otázku
    tables_context = load_relevant_tables(question["id"])

    chat_response = openai.chat.completions.create(
        model="o3-mini",
        #        model="gpt-4o-mini-2024-07-18",
        messages=[
            {
                "role": "system",
                "content": (
                    "You are an AI assistant that generates SQL database schemas. "
                    "Your response MUST ONLY contain valid SQL CREATE TABLE statements, "
                    "without any additional explanation or comments. "
                    "If multiple tables are needed, use FOREIGN KEY constraints to link them. "
                    "Do not include any additional text, disclaimers, or explanations."
                    "If a valid schema cannot be generated, output exactly: \"schema nelze vytvorit\"."
                )
            },
            {
                "role": "assistant",
                "content": (
                    "Example 1:\n"
                    "Input: '<p>Suppose I have this table:</p>\n\n<pre><code>id ¦ value ¦ idRelation\n------------------------\n1  ¦ 1     ¦ 1234\n1  ¦ 2     ¦ 1345\n1  ¦ 3     ¦ 1456\n2  ¦ 1     ¦ 8524\n2  ¦ 2     ¦ 6547\n3  ¦ 1     ¦ 9852\n4  ¦ 2     ¦ 4569\n4  ¦ 3     ¦ 4985\n</code></pre>\n\n<p>I need to use a min on the value variable grouping by id so that I can obtain the relationship id.</p>\n\n<p>Basically I need the following result</p>\n\n<pre><code>id ¦ value ¦ idRelation\n------------------------\n1  ¦ 1     ¦ 1234\n2  ¦ 1     ¦ 8524\n3  ¦ 1     ¦ 9852\n4  ¦ 2     ¦ 4569\n</code></pre>\n\n<p>I tried so far using WITH TIES but the problem is that I need the min of each id group not just the 1s.</p>\n\n<p>Thanks in advance</p>'\n"
                    "Output:\n"
                    "\"id\": \"52222032\",\n  \"kvoeficient\": 1,\n  \"odpoved\": \"CREATE TABLE Relations (\\n    id INT,\\n    value INT,\\n    idRelation INT,\\n    PRIMARY KEY (id, value, idRelation)\\n);\""
                )
            },
            {
                "role": "user",
                "content": question_text + "\n\nProvide only SQL CREATE TABLE statements, nothing else."
            }
        ]
    )

    odpoved = chat_response.choices[0].message.content
    sql_schemas = re.findall(r"CREATE TABLE\s+\w+\s*\(.*?\);", odpoved, re.DOTALL)
    odpoved = "\n\n".join(sql_schemas) if sql_schemas else "⚠️ No valid schema generated."
    kvoeficient = 1 if len(sql_schemas) > 0 else 0

    return {
        "id": question['id'],
        "question": question_text,
        "kvoeficient": kvoeficient,
        "odpoved": odpoved.strip()
    }


# API endpoint pro generování databázového schématu (zpracovává jednu otázku)
@app.post("/process-random-question", response_model=OutputData)
def process_random_question():
    question = pick_random_question()
    if not question or "body" not in question:
        print("⚠️ ERROR: No valid question found in dataset!")
        return {
            "id": -1,
            "question": "⚠️ No valid question found in dataset.",
            "kvoeficient": 0,
            "odpoved": "⚠️ No valid schema generated."
        }
    result = answer_question(question)
    return result


# Funkce pro spuštění FastAPI serveru
def start_api():
    uvicorn.run(app, host="127.0.0.1", port=8000)


# Funkce pro získání odpovědi z API pro jednu otázku
def get_question_and_response():
    try:
        response = requests.post("http://127.0.0.1:8000/process-random-question")
        if response.status_code == 200:
            return response.json()
        else:
            return {
                "id": -1,
                "question": "⚠️ API Error: Generated test question.",
                "kvoeficient": 0,
                "odpoved": "⚠️ API Error: Generated test schema:\n..."
            }
    except requests.exceptions.ConnectionError:
        return {
            "id": -1,
            "question": "⚠️ API not running! Generating test question...",
            "kvoeficient": 0,
            "odpoved": "⚠️ API not running! Generated test schema:\n..."
        }


# Interaktivní režim
def interactive_mode():
    while True:
        print(
            "\n🔹 Press '1' to generate a set number of random questions and answers,\nor '2' to process ALL questions from the input JSON, or 'q' to quit:")
        choice = input("👉 ")
        if choice == "1":
            while True:
                try:
                    num_questions = int(input("Kolik otázek chcete vygenerovat? 👉 "))
                    if num_questions < 1:
                        raise ValueError("Číslo musí být alespoň 1.")
                    break
                except ValueError as e:
                    print(f"❌ Neplatné číslo: {e}. Zkuste to prosím znovu.")
            all_questions = []
            all_answers = []
            for i in range(num_questions):
                response = get_question_and_response()
                question_data = {
                    "id": response["id"],
                    "question": response.get("question", "Unknown question")
                }
                all_questions.append(question_data)
                answer_data = {
                    "id": response["id"],
                    "odpoved": response.get("odpoved", ""),
                    "kvoeficient": response.get("kvoeficient", 0)
                }
                all_answers.append(answer_data)
            with open("questions_output.json", "w", encoding="utf-8") as qf:
                json.dump(all_questions, qf, ensure_ascii=False, indent=4)
            print("✅ 'questions_output.json' byl vytvořen.")
            with open("answers.json", "w", encoding="utf-8") as af:
                json.dump(all_answers, af, ensure_ascii=False, indent=4)
            print("✅ 'answers.json' byl vytvořen.")
        elif choice == "2":
            # Načteme všechny otázky ze souboru
            questions = load_questions_from_json()
            if not questions:
                print("❌ Nebyly nalezeny žádné otázky v souboru!")
                continue

            all_questions = []
            all_answers = []

            for q in questions:
                # Zpracování každé otázky stejnou logikou jako u volby "1"
                result = answer_question(q)
                all_questions.append({
                    "id": result["id"],
                    "question": result["question"]
                })
                all_answers.append({
                    "id": result["id"],
                    "odpoved": result["odpoved"],
                    "kvoeficient": result["kvoeficient"]
                })
                print(f"✅ Zpracována otázka s ID: {result['id']}")

            # Uložení výsledků do souborů
            with open("all_questions_output.json", "w", encoding="utf-8") as qf:
                json.dump(all_questions, qf, ensure_ascii=False, indent=4)
            print("✅ 'all_questions_output.json' byl vytvořen.")

            with open("all_answers.json", "w", encoding="utf-8") as af:
                json.dump(all_answers, af, ensure_ascii=False, indent=4)
            print("✅ 'all_answers.json' byl vytvořen.")

if __name__ == "__main__":
    #load()
    """questions = load_questions_from_extract()
    for q in questions:
        print(f"Question ID: {q['id']}")
        print(f"Question Body: {q['body']}")
        for a in q['answers']:
            print(f"  Answer Body: {a['body']}")
        print()"""

#process_questions()
#pick_random_question_to_work()
# Spustí FastAPI server v jiném vlákně
    api_thread = threading.Thread(target=start_api, daemon=True)
    api_thread.start()

    # Spustí konzolový interaktivní režim
    interactive_mode()