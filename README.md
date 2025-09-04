# 🏢 NSE Stock Analysis Tool

> **Real-time NSE stock data analysis for Large Caps and Mid-Cap candidates**

[![Streamlit App](https://static.streamlit.io/badges/streamlit_badge_black_white.svg)](https://your-app-url.streamlit.app)

## 🚀 Features

- **📊 Real-time Stock Data**: Live prices, market cap, PE ratios, and more
- **🔍 Advanced Filtering**: Filter by sector, market cap, PE slabs
- **💰 Corporate Actions**: Track dividends and AGMs for large-cap stocks  
- **📈 Performance Metrics**: 52-week highs/lows, VWAP, trading volume
- **📥 Export Options**: Download data as CSV or Excel
- **⚡ Optimized Performance**: Intelligent caching and concurrent processing

## 🛠️ Tech Stack

- **Frontend**: Streamlit
- **Data Processing**: Pandas, NumPy
- **API Integration**: NSE India APIs
- **Deployment**: Streamlit Community Cloud
- **Caching**: Streamlit native caching

## 📋 Quick Start

### Local Development
```bash
# Clone the repository
git clone https://github.com/yourusername/nse-stock-analysis.git
cd nse-stock-analysis

# Install dependencies
pip install -r requirements.txt

# Run the application
streamlit run app.py
```

### Access the Live App
🌐 **Live Application**: [https://your-app-url.streamlit.app](https://live-nse-data.streamlit.app/)

## 📊 Data Sources

- **NSE India**: Official NSE APIs for stock data
- **Market Cap Data**: Cached and updated regularly
- **Corporate Actions**: Real-time dividend and AGM information

## 🔧 Configuration

### Environment Setup
- Python 3.8+
- Required packages in `requirements.txt`
- NSE API access (no authentication required)

### Performance Settings
- **Workers**: 6 concurrent workers (optimized for cloud deployment)
- **Timeouts**: 8-second per request
- **Caching**: Multi-level caching strategy

## 📈 Usage

### Stock Analysis
1. **Select Dataset**: Choose between Large Caps or Mid-Cap Candidates
2. **Apply Filters**: Filter by sector or sort by various metrics
3. **View Data**: Real-time stock information with key metrics
4. **Export**: Download filtered data as CSV or Excel

### Corporate Actions
1. **Dividends**: Track upcoming dividend announcements
2. **AGMs**: Monitor Annual General Meetings
3. **Timeline**: Customizable date range (7-120 days ahead)

## 🔄 Data Refresh

- **Auto-refresh**: Optional 5-minute automatic updates
- **Manual Refresh**: On-demand data refresh
- **Cache Strategy**: 
  - Stock prices: 2-minute cache
  - Market cap: 5-minute cache
  - Corporate actions: 10-minute cache

## 🛡️ Security & Access

- **Internal Use**: Designed for team/organizational use
- **No Authentication**: Currently open access (can be enhanced)
- **Data Privacy**: No sensitive data stored permanently

## 📱 Responsive Design

- **Mobile Friendly**: Optimized for mobile and tablet viewing
- **Progressive Loading**: Smooth loading experience with progress indicators
- **Error Handling**: Graceful error management and user feedback

## 🔧 Maintenance

### Regular Updates
- Market cap data refreshes automatically
- Symbol lists updated via JSON files
- Performance monitoring through logs

### Troubleshooting
- Check Streamlit Cloud logs for errors
- Monitor NSE API availability
- Verify internet connectivity for data fetching

## 📞 Support

For technical issues or feature requests:
- Check the [Issues](https://github.com/yourusername/nse-stock-analysis/issues) page
- Review deployment logs in Streamlit Cloud
- Contact the development team

## 🤝 Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly
5. Submit a pull request

## 📄 License

This project is for internal use only. All rights reserved.

---

## 🏷️ Tags

`streamlit` `nse` `stocks` `india` `finance` `real-time` `data-analysis` `dashboard`

---

**⭐ Star this repository if it helps your team with stock analysis!**