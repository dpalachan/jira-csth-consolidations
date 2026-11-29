import pandas as pd

df = pd.read_excel(r'Z:\Jira_TEBET\ConsololidationsTH_v2\Before_Jira_Loading\08.ΕΝΑΕΡΙΕΣ ΚΑΛΩΔΙΑΚΕΣ ΒΛΑΒΕΣ.xlsx')
df['date_col'] = pd.to_datetime(df['Ημερομηνία ανάθεσης'], errors='coerce')

problem_all = df[(df['date_col'].dt.day.isin([17, 18]))]
problem_june = df[
    (df['date_col'].dt.day.isin([17, 18])) &
    (df['date_col'].dt.month == 6) &
    (df['date_col'].dt.year == 2026)
]

print("All records with day 17 or 18 (any month):")
print(f"  Total: {len(problem_all)}")
print("\nDate breakdown:")
for d in sorted(problem_all['date_col'].dropna().unique()):
    count = (problem_all['date_col'] == d).sum()
    print(f"  {d.strftime('%Y-%m-%d')}: {count} records")

print(f"\n\nJune 2026 records only (days 17 & 18):")
print(f"  Total: {len(problem_june)}")
if len(problem_june) > 0:
    print("\nSample:")
    print(problem_june[['SR', 'Ημερομηνία ανάθεσης', 'Διεύθυνση', 'ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ']].head(5).to_string(index=False))
