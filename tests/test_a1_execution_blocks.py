from biomni.agent.execution_blocks import extract_a1_execution_block


def test_execution_block_parser_extracts_language_and_normalized_code():
    python_block = extract_a1_execution_block("<execute>print(2 + 4)</execute>")
    assert python_block is not None
    assert python_block.language == "python"
    assert python_block.code == "print(2 + 4)"

    r_block = extract_a1_execution_block("<execute>#!R\nlibrary(stats)\nprint(pi)</execute>")
    assert r_block is not None
    assert r_block.language == "r"
    assert r_block.code == "library(stats)\nprint(pi)"

    bash_block = extract_a1_execution_block("<execute>#!BASH\necho hello</execute>")
    assert bash_block is not None
    assert bash_block.language == "bash"
    assert bash_block.code == "echo hello"

    cli_block = extract_a1_execution_block("<execute>#!CLI\nls\n-la</execute>")
    assert cli_block is not None
    assert cli_block.language == "bash"
    assert cli_block.code == "ls -la"


def test_execution_block_parser_accepts_incomplete_or_uppercase_tags():
    incomplete = extract_a1_execution_block("<execute>print('ok')")
    assert incomplete is not None
    assert incomplete.language == "python"
    assert incomplete.code == "print('ok')"

    uppercase = extract_a1_execution_block("<EXECUTE>#!BASH\necho ok</EXECUTE>")
    assert uppercase is not None
    assert uppercase.language == "bash"
    assert uppercase.code == "echo ok"
