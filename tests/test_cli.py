from pathlib import Path

from dtb_gerador import DEFAULT_ROOT_DIR, DEFAULT_OUTPUT_DIRNAME, parse_args


def test_parse_args_uses_default_root_and_output_convention():
    args = parse_args([])

    assert args.root == DEFAULT_ROOT_DIR
    assert args.output is None
    assert DEFAULT_OUTPUT_DIRNAME == "SAIDA"


def test_parse_args_accepts_root_and_explicit_output():
    args = parse_args(["entrada", "--output", "resultado"])

    assert args.root == Path("entrada")
    assert args.output == Path("resultado")
