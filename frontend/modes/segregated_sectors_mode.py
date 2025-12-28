import streamlit as st
import pandas as pd
import os

def render_segregated_sectors_mode():
    st.markdown("<h1 style='margin-bottom: 20px;'>Segregated Sectors</h1>", unsafe_allow_html=True)
    
    # Directory where segregated CSVs are stored
    segregated_dir = os.path.join("Stock Lists", "Segregated")
    
    if not os.path.exists(segregated_dir):
        st.warning(f"Directory not found: {segregated_dir}. Please run 'segregate_sectors.py' first.")
        return

    # List all CSV files
    files = [f for f in os.listdir(segregated_dir) if f.endswith(".csv")]
    
    if not files:
        st.info("No segregated sector files found. Please process some data first.")
        return
        
    # Clean up filenames for display (remove .csv)
    # Map display name to filename
    file_map = {f.replace(".csv", ""): f for f in files}
    display_names = sorted(list(file_map.keys()))
    
    selected_sector = st.selectbox("Select Sector", display_names)
    
    if selected_sector:
        filename = file_map[selected_sector]
        file_path = os.path.join(segregated_dir, filename)
        
        try:
            df = pd.read_csv(file_path)
            
            # Display metrics
            st.metric("Total Stocks", len(df))
            
            # Display Data
            st.dataframe(df, use_container_width=True, hide_index=True)
            
            # Download Button
            csv = df.to_csv(index=False).encode('utf-8')
            st.download_button(
                label=f"Download {selected_sector} CSV",
                data=csv,
                file_name=filename,
                mime='text/csv',
            )
            
        except Exception as e:
            st.error(f"Error loading file: {e}")
