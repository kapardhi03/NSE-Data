"""
Export Utility Functions

This module provides reusable functions for creating download buttons
for CSV and Excel file exports in the NSE application.
"""

import io
from datetime import datetime
import pandas as pd
import streamlit as st
from zoneinfo import ZoneInfo


# India Standard Time timezone
IST = ZoneInfo("Asia/Kolkata")


def create_csv_download_button(df: pd.DataFrame, filename_prefix: str, label: str = "📄 Download CSV") -> None:
    """
    Create a Streamlit download button for CSV export.

    Args:
        df: Pandas DataFrame to export
        filename_prefix: Prefix for the generated filename (e.g., 'large_caps_all_sectors')
        label: Button label text, defaults to '📄 Download CSV'

    Returns:
        None (renders a Streamlit download button)

    Example:
        >>> create_csv_download_button(df, "large_caps_technology", "Download Tech Stocks CSV")
    """
    timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
    csv_bytes = df.to_csv(index=False).encode("utf-8")

    st.download_button(
        label,
        data=csv_bytes,
        file_name=f"{filename_prefix}_{timestamp}.csv",
        mime="text/csv",
    )


def create_excel_download_button(df: pd.DataFrame, filename_prefix: str, label: str = "📊 Download Excel",
                                  sheet_name: str = "Data") -> None:
    """
    Create a Streamlit download button for Excel export.

    Args:
        df: Pandas DataFrame to export
        filename_prefix: Prefix for the generated filename (e.g., 'large_caps_all_sectors')
        label: Button label text, defaults to '📊 Download Excel'
        sheet_name: Name of the Excel sheet, defaults to 'Data'

    Returns:
        None (renders a Streamlit download button)

    Example:
        >>> create_excel_download_button(df, "large_caps_technology", "Download Tech Stocks Excel")
    """
    timestamp = datetime.now(IST).strftime('%Y%m%d_%H%M%S')
    buf = io.BytesIO()

    with pd.ExcelWriter(buf, engine="openpyxl") as writer:
        df.to_excel(writer, sheet_name=sheet_name, index=False)

    st.download_button(
        label,
        data=buf.getvalue(),
        file_name=f"{filename_prefix}_{timestamp}.xlsx",
        mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def create_download_section(df: pd.DataFrame, dataset: str, chosen_sector: str = "All Sectors") -> None:
    """
    Create a complete download section with both CSV and Excel export buttons.

    This function creates a two-column layout with CSV download on the left
    and Excel download on the right. Filenames are automatically generated
    based on dataset, sector, and timestamp.

    Args:
        df: Pandas DataFrame to export
        dataset: Name of the dataset (e.g., 'Large Caps', 'Candidates')
        chosen_sector: Selected sector name, defaults to 'All Sectors'

    Returns:
        None (renders Streamlit UI components)

    Example:
        >>> create_download_section(view_df, "Large Caps", "Technology")
    """
    st.subheader("📥 Download Data")
    col1, col2 = st.columns(2)

    # Sanitize sector name for filename
    safe_sector = ("all" if chosen_sector == "All Sectors" else chosen_sector).replace(" ", "_").lower()
    # Sanitize dataset name for filename
    safe_dataset = dataset.replace(' ', '_').lower()
    # Combine for filename prefix
    filename_prefix = f"{safe_dataset}_{safe_sector}"

    with col1:
        create_csv_download_button(df, filename_prefix)

    with col2:
        create_excel_download_button(df, filename_prefix)
