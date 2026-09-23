# NYC Third Spaces Capstone

An NYU CUSP Capstone project analyzing the accessibility, availability, and community needs of third spaces for children and older adults in New York City through qualitative research, spatial analysis, and interactive data visualization.

## Project Structure

```
.
├── data/
│   ├── raw/          # Original, immutable data (not tracked by git)
│   └── processed/    # Cleaned / intermediate data (not tracked by git)
├── notebooks/        # Jupyter notebooks for exploration and analysis
├── src/              # Reusable Python code
├── outputs/
│   └── figures/      # Generated charts and maps
├── requirements.txt
└── README.md
```

## Setup

Requires Python 3.12.

```bash
# Option 1: venv
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

# Option 2: conda
conda create -n third-spaces python=3.12
conda activate third-spaces
pip install -r requirements.txt
```

## Data

Data files are not committed to the repository. Place raw data in `data/raw/`.
