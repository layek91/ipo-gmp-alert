name: Update IPO GMP Data

on:
  schedule:
    # প্রতি ৩০ মিনিট পর পর অটোমেটিক রান হবে
    - cron: '*/30 * * * *'
  workflow_dispatch: # ম্যানুয়ালি 'Run workflow' বাটন দিয়ে রান করার জন্য

permissions:
  contents: write

jobs:
  update-data:
    runs-on: ubuntu-latest

    steps:
      - name: Checkout repository
        uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'

      - name: Install dependencies
        run: |
          pip install requests beautifulsoup4

      - name: Run fetch_gmp.py
        env:
          TELEGRAM_BOT_TOKEN: ${{ secrets.TELEGRAM_BOT_TOKEN }}
          TELEGRAM_CHAT_ID: ${{ secrets.TELEGRAM_CHAT_ID }}
        run: python fetch_gmp.py

      - name: Commit and push updated JSON files
        run: |
          git config --global user.name "github-actions[bot]"
          git config --global user.email "41898282+github-actions[bot]@users.noreply.github.com"
          git add ipo_data.json sent_gmp_cache.json
          git diff --quiet && git diff --staged --quiet || (git commit -m "Update IPO GMP data" && git push)
