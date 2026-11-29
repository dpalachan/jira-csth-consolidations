"""Check unique ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ values that need to be mapped"""
import pandas as pd

df = pd.read_excel(r'Z:\Jira_TEBET\ConsololidationsTH_v2\Before_Jira_Loading\08.ΕΝΑΕΡΙΕΣ ΚΑΛΩΔΙΑΚΕΣ ΒΛΑΒΕΣ.xlsx')
df['date_col'] = pd.to_datetime(df['Ημερομηνία ανάθεσης'], errors='coerce')

problem = df[(df['date_col'].dt.day.isin([17, 18]))]

print("ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ values in problem records:")
print("=" * 60)

unique_vals = problem['ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ'].dropna().unique()
for val in sorted(unique_vals):
    count = (problem['ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ'] == val).sum()
    sanitized = val.replace(' ', '_').replace('(', '').replace(')', '').replace('/', '_')
    sanitized = ''.join(c for c in sanitized if c.isalnum() or c in ['_', '-'])
    print(f"  '{val}' -> '{sanitized}' (count: {count})")

print(f"\nTotal unique values: {len(unique_vals)}")
print(f"Total records with ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ: {problem['ΣΥΝΕΡΓΕΙΟ ΕΝΑΕΡΙΩΝ'].notna().sum()}")
print(f"Total problem records: {len(problem)}")
