"""Unit tests for app.shared.locale (PBI-26 AC5, SCRUM-354).

Validates:
- Language only accepts the two supported values
- format_date follows the language (5 November 2026 vs November 5, 2026)
- format_number follows the language (1.000,50 vs 1,000.50), including rounding,
  sign, zero decimals and invalid input
"""

from datetime import date, datetime
from decimal import Decimal

import pytest

from app.shared.locale import Language, format_date, format_number

ID_MONTHS = [
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]
EN_MONTHS = [
    "January",
    "February",
    "March",
    "April",
    "May",
    "June",
    "July",
    "August",
    "September",
    "October",
    "November",
    "December",
]


class TestLanguage:
    def test_values_are_lowercase_codes(self):
        # Arrange / Act
        values = {language.value for language in Language}

        # Assert
        assert values == {"id", "en"}

    @pytest.mark.parametrize("raw", ["fr", "EN", "Id", "", "english"])
    def test_rejects_anything_else(self, raw):
        # Act / Assert
        with pytest.raises(ValueError):
            Language(raw)


class TestFormatDate:
    def test_indonesian_matches_the_acceptance_example(self):
        # Arrange
        value = date(2026, 11, 5)

        # Act
        result = format_date(value, Language.ID)

        # Assert
        assert result == "5 November 2026"

    def test_english_puts_month_first_with_comma(self):
        # Arrange
        value = date(2026, 11, 5)

        # Act
        result = format_date(value, Language.EN)

        # Assert
        assert result == "November 5, 2026"

    @pytest.mark.parametrize("month", range(1, 13))
    def test_every_month_has_a_name_in_both_languages(self, month):
        # Arrange
        value = date(2026, month, 28)

        # Act
        indonesian = format_date(value, Language.ID)
        english = format_date(value, Language.EN)

        # Assert
        assert indonesian == f"28 {ID_MONTHS[month - 1]} 2026"
        assert english == f"{EN_MONTHS[month - 1]} 28, 2026"

    def test_day_is_not_zero_padded(self):
        # Act
        result = format_date(date(2026, 1, 1), Language.ID)

        # Assert
        assert result == "1 Januari 2026"

    def test_datetime_uses_its_calendar_day(self):
        # Arrange
        value = datetime(2026, 5, 1, 23, 59)

        # Act
        result = format_date(value, Language.EN)

        # Assert
        assert result == "May 1, 2026"


class TestFormatNumber:
    def test_indonesian_matches_the_acceptance_example(self):
        # Act
        result = format_number(1000.5, Language.ID)

        # Assert
        assert result == "1.000,50"

    def test_english_uses_comma_for_thousands_and_dot_for_decimals(self):
        # Act
        result = format_number(1000.5, Language.EN)

        # Assert
        assert result == "1,000.50"

    @pytest.mark.parametrize(
        ("value", "indonesian", "english"),
        [
            (0, "0,00", "0.00"),
            (999.9, "999,90", "999.90"),
            (1234567890.126, "1.234.567.890,13", "1,234,567,890.13"),
            (Decimal("0.125"), "0,13", "0.13"),
            (2.675, "2,68", "2.68"),
            (-1234.5, "-1.234,50", "-1,234.50"),
        ],
    )
    def test_grouping_rounding_and_sign(self, value, indonesian, english):
        # Act
        result_id = format_number(value, Language.ID)
        result_en = format_number(value, Language.EN)

        # Assert
        assert result_id == indonesian
        assert result_en == english

    def test_zero_decimals_drops_the_separator(self):
        # Act
        result = format_number(1234567, Language.ID, decimals=0)

        # Assert
        assert result == "1.234.567"

    def test_tiny_negative_rounds_to_plain_zero(self):
        # Act
        result = format_number(Decimal("-0.001"), Language.EN)

        # Assert
        assert result == "0.00"

    @pytest.mark.parametrize("value", [Decimal("NaN"), Decimal("Infinity"), float("inf")])
    def test_rejects_values_that_are_not_finite(self, value):
        # Act / Assert
        with pytest.raises(ValueError, match="finite"):
            format_number(value, Language.EN)

    def test_rejects_negative_decimals(self):
        # Act / Assert
        with pytest.raises(ValueError, match="decimals"):
            format_number(1, Language.EN, decimals=-1)
