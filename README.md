# NYC Third Spaces Capstone

An NYU CUSP Capstone project analyzing the accessibility, availability, and community needs of third spaces for children and older adults in New York City through qualitative research, spatial analysis, and interactive data visualization.

The Advan analysis maps places with sustained visitation and dwell patterns observed in 2026 and ranks eligible locations for a 13-week CatBoost forecast. The method notes explain the forecast rules, 2025 model selection, 2026 holdout results, and how to reproduce both maps. [Advan analysis and forecast README](src/advan_forecast/README.md)

## Setup

Requires Python 3.12.

```bash
# Option 1: conda
conda create -n third-spaces python=3.12
conda activate third-spaces
pip install -r requirements.txt
```
