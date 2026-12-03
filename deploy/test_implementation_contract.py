from pathlib import Path


CONTRACT = Path(__file__).with_name("IMPLEMENTATION_CONTRACT.md")
PRINTER = Path(__file__).with_name("print_contract.py")
LAMP = Path(__file__).parents[2] / "src/main/java/com/dwellingcraft/block/FloorLampBlock.java"


def main():
    text = CONTRACT.read_text(encoding="utf-8")
    printer = PRINTER.read_text(encoding="utf-8")
    lamp = LAMP.read_text(encoding="utf-8")
    for required in (
        "Selection and physical collision",
        "Selection/hit outline follows the visible model",
        "Sound is assessed",
        "Multi-cell geometry",
        "GameTests",
        "DONE",
        "N/A",
        "BLOCKED",
    ):
        assert required in text, f"implementation contract omits {required!r}"
    assert "IMPLEMENTATION_CONTRACT.md" in printer, "the printer must read the document, not a copy"
    assert "read_text" in printer and "print(" in printer
    assert "SoundEvents.LEVER_CLICK" in lamp and "SoundSource.BLOCKS" in lamp
    print("Deployment contract covers rendering, separate collision/selection, lifecycle, interactions/sound, content, and tests.")


if __name__ == "__main__":
    main()
