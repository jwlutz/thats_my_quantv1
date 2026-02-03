#!/usr/bin/env python
"""
Visualize indicator selector results.
"""

import pandas as pd
import matplotlib.pyplot as plt
import numpy as np

# Read results
results = pd.read_csv('/Users/nate/quant/thats_my_quantv1/1_month_data/indicator_selection_results.csv')

# Parse combo column (it's stored as string representation of list)
import ast
results['combo_parsed'] = results['combo'].apply(ast.literal_eval)
results['combo_str'] = results['combo_parsed'].apply(lambda x: ' + '.join(x))

print("Top 10 Indicator Combinations:")
print("="*80)
for idx, row in results.iterrows():
    print(f"{idx+1}. {row['combo_str']}")
    print(f"   F1: {row['f1_score']:.4f} | Acc: {row['accuracy']:.4f} | "
          f"Prec: {row['precision']:.4f} | Recall: {row['recall']:.4f}")
    print()

# Create visualizations
fig, axes = plt.subplots(2, 2, figsize=(15, 12))
fig.suptitle('Indicator Selector Results - Top 10 Combinations', fontsize=16, fontweight='bold')

# 1. F1 Score comparison
ax1 = axes[0, 0]
colors = plt.cm.viridis(np.linspace(0, 1, 10))
bars1 = ax1.barh(range(10), results['f1_score'], color=colors)
ax1.set_yticks(range(10))
ax1.set_yticklabels([f"{i+1}. {c[:30]}..." if len(c) > 30 else f"{i+1}. {c}" 
                      for i, c in enumerate(results['combo_str'])], fontsize=8)
ax1.set_xlabel('F1 Score', fontweight='bold')
ax1.set_title('F1 Score by Combination', fontweight='bold')
ax1.invert_yaxis()
ax1.grid(axis='x', alpha=0.3)
for i, (bar, val) in enumerate(zip(bars1, results['f1_score'])):
    ax1.text(val + 0.005, i, f'{val:.3f}', va='center', fontsize=8)

# 2. Accuracy comparison
ax2 = axes[0, 1]
bars2 = ax2.barh(range(10), results['accuracy'], color=colors)
ax2.set_yticks(range(10))
ax2.set_yticklabels([f"{i+1}. {c[:30]}..." if len(c) > 30 else f"{i+1}. {c}" 
                      for i, c in enumerate(results['combo_str'])], fontsize=8)
ax2.set_xlabel('Accuracy', fontweight='bold')
ax2.set_title('Accuracy by Combination', fontweight='bold')
ax2.invert_yaxis()
ax2.grid(axis='x', alpha=0.3)
for i, (bar, val) in enumerate(zip(bars2, results['accuracy'])):
    ax2.text(val + 0.005, i, f'{val:.3f}', va='center', fontsize=8)

# 3. Precision vs Recall scatter
ax3 = axes[1, 0]
scatter = ax3.scatter(results['recall'], results['precision'], 
                     s=results['f1_score']*500, c=range(10), 
                     cmap='viridis', alpha=0.6, edgecolors='black', linewidth=1.5)
for idx, row in results.iterrows():
    ax3.annotate(f"{idx+1}", (row['recall'], row['precision']), 
                ha='center', va='center', fontweight='bold', fontsize=9)
ax3.set_xlabel('Recall', fontweight='bold')
ax3.set_ylabel('Precision', fontweight='bold')
ax3.set_title('Precision vs Recall (bubble size = F1 score)', fontweight='bold')
ax3.grid(True, alpha=0.3)

# 4. All metrics for top 5
ax4 = axes[1, 1]
top5 = results.head(5)
x = np.arange(5)
width = 0.2
metrics = ['accuracy', 'precision', 'recall', 'f1_score']
metric_labels = ['Accuracy', 'Precision', 'Recall', 'F1 Score']
colors_metrics = ['#2ecc71', '#3498db', '#e74c3c', '#f39c12']

for i, (metric, label, color) in enumerate(zip(metrics, metric_labels, colors_metrics)):
    offset = (i - 1.5) * width
    ax4.bar(x + offset, top5[metric], width, label=label, color=color, alpha=0.8)

ax4.set_xlabel('Combination Rank', fontweight='bold')
ax4.set_ylabel('Score', fontweight='bold')
ax4.set_title('Top 5 Combinations - All Metrics', fontweight='bold')
ax4.set_xticks(x)
ax4.set_xticklabels([f"#{i+1}" for i in range(5)])
ax4.legend(loc='lower right')
ax4.grid(axis='y', alpha=0.3)
ax4.set_ylim([0, 1])

plt.tight_layout()
output_file = '/Users/nate/quant/thats_my_quantv1/1_month_data/indicator_selection_visualization.png'
plt.savefig(output_file, dpi=150, bbox_inches='tight')
print(f"\n✅ Visualization saved to {output_file}")

# Indicator frequency analysis
print("\n" + "="*80)
print("Indicator Frequency in Top 10:")
print("="*80)
indicator_counts = {}
for combo in results['combo_parsed']:
    for indicator in combo:
        indicator_counts[indicator] = indicator_counts.get(indicator, 0) + 1

sorted_indicators = sorted(indicator_counts.items(), key=lambda x: x[1], reverse=True)
for indicator, count in sorted_indicators:
    bar = '█' * count
    print(f"{indicator:20s} {bar} ({count}/10)")

print("\n🏆 Most valuable indicators: ATR-14, MACD Signal, MACD")
