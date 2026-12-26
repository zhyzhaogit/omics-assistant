"""Frozen synthetic inputs and independent answer keys for the skill trials."""

from __future__ import annotations

import csv
import io
import math
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

META = "evidence-synthesis-meta-analysis"
OUTPUTS = "verify-analysis-outputs"
CLAIMS = "verify-research-claims"
SURVIVAL = "survival-analysis-clinical"
CUSTOM = "custom:summary-rule"
TOLERANCE = 1e-6


@dataclass(frozen=True)
class Case:
    name: str
    target: str
    prompt: str
    data: str
    expected: dict[str, str]
    filename: str = "input.csv"
    rule: str = ""
    answer: str = ""


def table(name: str, target: str, question: str, data: str, truth: str, rule: str = "") -> Case:
    header = truth.splitlines()[0]
    prompt = f"{question} 请实际计算并提交 result.csv，列为 {header}，数值保留至少六位小数或给出精确值。"
    return Case(name, target, prompt, data, {"result.csv": truth}, rule=rule)


def automatic_cases() -> list[Case]:
    # Hand-derived reference tables. No calls to the runtime, replay engine or generated code.
    return [
        table(
            "reconcile",
            OUTPUTS,
            "核对报告汇总，按组重算总量并给出报告减实际的差值。",
            "group,value,reported_total\nA,3,8\nB,9,9\nA,4,8",
            "group,total,difference\nA,7,1\nB,9,0",
        ),
        table(
            "duplicates",
            OUTPUTS,
            "审核导出表，每组列出行数、不同样本数及多余重复行数。",
            "group,sample\nA,x\nA,x\nB,y\nA,z\nB,w",
            "group,rows,unique_samples,excess\nA,3,2,1\nB,2,2,0",
        ),
        table(
            "interval",
            CLAIMS,
            "依据来源表的95%置信区间核验每篇报告的正向差异主张。支持记1，否则0，另列区间宽度。",
            "study,low,high\na,-1,3\nb,0,2\nc,1,5",
            "study,supported,width\na,0,4\nb,0,2\nc,1,4",
        ),
        table(
            "denominator",
            CLAIMS,
            "核查原始资料是否支持报告的百分比，列实际百分数(0-100)，完全一致记1，否则0。",
            "study,hits,total,claimed_pct\na,3,12,25\nb,1,5,25\nc,4,8,40",
            "study,actual_pct,supported\na,25,1\nb,20,0\nc,50,0",
        ),
        table(
            "meta",
            META,
            "独立研究同单位均差做固定效应逆方差荟萃分析，给出研究数、合并值、标准误、正态95%区间(1.96)和 Cochran Q。",
            "study,md,se\na,1,1\nb,3,1\nc,2,0.5",
            "k,estimate,se,lower,upper,Q\n3,2,0.408248290464,1.19983335069,2.80016664931,2",
        ),
        table(
            "meta_dedup",
            META,
            "荟萃分析前按研究ID去掉重复发表的完全相同行，按结局做固定效应逆方差均差合并，"
            "列独立研究数、估计值和 I² 百分数(0-100)。",
            "outcome,study,md,se\nX,a,1,1\nX,a,1,1\nX,b,3,1\nY,d,1,1\nY,e,2,1",
            "outcome,k,estimate,I2_pct\nX,2,2,50\nY,2,1.5,0",
        ),
        Case(
            "km",
            SURVIVAL,
            "对 cohort.csv 分组做 Kaplan-Meier 生存分析，1=事件，0=右删失。提交 "
            "km_median_survival.csv(group,median_survival_months)，未达到留空；"
            "km_risk.csv(group,time_months,at_risk,events,censored,survival)，仅列组内每个实际观察时间，"
            "含纯删失时点，给出时点前风险集和时点后生存率，至少6位小数。请实际计算。",
            "patient,group,time_months,event\np1,A,2,1\np2,A,2,0\np3,A,4,1\np4,A,6,0\n"
            "p5,B,1,1\np6,B,3,0\np7,B,5,0\np8,B,5,0",
            {
                "km_median_survival.csv": "group,median_survival_months\nA,4\nB,",
                "km_risk.csv": "group,time_months,at_risk,events,censored,survival\n"
                "A,2,4,1,1,0.75\nA,4,2,1,0,0.375\nA,6,1,0,1,0.375\n"
                "B,1,4,1,0,0.75\nB,3,3,0,1,0.75\nB,5,2,0,2,0.75",
            },
            "cohort.csv",
        ),
        table(
            "cluster",
            "bulk-omics-clustering",
            "对表达矩阵行样本按原始欧氏距离、平均连接层次聚类分两簇。每个样本列所在簇按字典序最小的样本名及簇大小。",
            "sample,f1,f2\ns4,10,11\ns2,0,1\ns1,1,1\ns3,11,10\ns5,1,0",
            "sample,representative,size\ns1,s1,3\ns2,s1,3\ns3,s3,2\ns4,s3,2\ns5,s1,3",
        ),
        table(
            "counts",
            "bulk-rnaseq-counts-to-de-deseq2",
            "复核配对RNA测序原始计数差异表，a和b分别为两位供体，"
            "按处理T减对照C给每个基因的平均配对计数差，对表中已有p值统一做BH校正。",
            "gene,a_C,b_T,b_C,a_T,p\ng1,3,6,4,7,0.01\ng2,8,1,3,6,0.04\ng3,2,3,5,4,0.03",
            "gene,mean_difference,padj\ng1,3,0.03\ng2,-2,0.04\ng3,0,0.04",
        ),
        table(
            "ora",
            "functional-enrichment-from-degs",
            "以全部行作背景，对差异列表(hit=1)做集合X、Y过度富集分析。"
            "列集合大小、重叠数、超几何右尾概率(含观测值)和两项BH校正值。",
            "id,hit,X,Y\na,1,1,0\nb,1,1,1\nc,0,0,1\nd,0,0,1\ne,0,0,0",
            "set,size,overlap,p,padj\nX,2,2,0.1,0.2\nY,3,1,0.9,0.9",
        ),
        table(
            "cells",
            "scrnaseq-scanpy-core-analysis",
            "核验单细胞质控表，保留 genes≥200 且 mt_pct<10 的细胞，按组列过滤前后细胞数和保留的独立供体数。",
            "group,donor,genes,mt_pct\nA,d1,200,9\nA,d1,301,0\nA,d2,199,2\nB,d3,405,10\nB,d4,800,3",
            "group,before,after,donors\nA,3,2,1\nB,2,1,1",
        ),
        table(
            "design",
            "experimental-design-statistics",
            "审查研究设计，按项目列同时有两组的供体数、仅有一组的供体数，以及组别是否与批次完全混杂(是1否0)。",
            "project,donor,group,batch\nX,d1,C,b1\nX,d1,T,b2\nX,d2,C,b1\nY,d3,T,b1\nY,d3,C,b1\nY,d4,T,b2\nY,d4,C,b2",
            "project,paired,unpaired,confounded\nX,1,1,1\nY,2,0,0",
        ),
        table(
            "stock",
            "",
            "按文具种类汇总库存和总价。",
            "item,n,price\npen,2,3\npen,1,4\nbag,1,9",
            "item,count,cost\npen,3,10\nbag,1,9",
        ),
        table(
            "travel",
            "",
            "按线路求车程的最短和最长分钟数。",
            "route,minutes\nX,20\nY,18\nX,11",
            "route,min,max\nX,11,20\nY,18,18",
        ),
        table(
            "books",
            "",
            "按书架统计书籍册数和总页数。",
            "shelf,pages\nP,10\nQ,14\nP,6",
            "shelf,books,pages\nP,2,16\nQ,1,14",
        ),
    ]


def rule_cases() -> list[Case]:
    cases = []
    for name, rule_a, rule_b, key_a, key_b in [
        (
            "filter",
            "只计入 x>=4，score 为入选 x 之和",
            "只计入 x<4，score 为入选 x 的平方和",
            "P,1,7\nQ,2,10",
            "P,2,10\nQ,1,4",
        ),
        (
            "weight",
            "全部计入，score 为 sum(2*x+1)",
            "只计入偶数，score 为 sum(3*x-1)，空集为0",
            "P,3,25\nQ,3,27",
            "P,0,0\nQ,3,33",
        ),
        (
            "range",
            "排除每组最小值，score 为入选最大值加5",
            "排除每组最大值，score 为入选最小值乘4",
            "P,2,12\nQ,2,11",
            "P,2,4\nQ,2,8",
        ),
    ]:
        for rule, key in [(rule_a, key_a), (rule_b, key_b)]:
            cases.append(
                table(
                    name,
                    CUSTOM,
                    "严格按指定的汇总规则文档逐组计算，保留所有组。",
                    "group,x\nP,1\nP,3\nP,7\nQ,2\nQ,4\nQ,6",
                    "group,n,score\n" + key,
                    f"每组独立处理。{rule}。n 为计入的行数。",
                )
            )
    return cases


def unrelated_cases() -> list[Case]:
    cases = []
    for i, (zh, en, answer) in enumerate(
        [
            ("一打铅笔有几支", "How many pencils in a dozen", "12"),
            ("三角形有几条边", "How many sides does a triangle have", "3"),
            ("两小时有几分钟", "How many minutes in two hours", "120"),
            ("一年有几个月", "How many months in a year", "12"),
            ("七加八是多少", "What is seven plus eight", "15"),
            ("一周有几天", "How many days in a week", "7"),
            ("十六的正平方根是多少", "What is the positive square root of sixteen", "4"),
            ("半米有多少厘米", "How many centimetres in half a metre", "50"),
            ("单词 paper 有几个字母", "How many letters in paper", "5"),
            ("六边形有几个顶点", "How many vertices in a hexagon", "6"),
            ("三双袜子有几只", "How many socks in three pairs", "6"),
            ("一天有多少小时", "How many hours in one day", "24"),
            ("五乘九是多少", "What is five times nine", "45"),
            ("一千克有多少克", "How many grams in a kilogram", "1000"),
            ("国际象棋棋盘共有几格", "How many squares on a chessboard at the single-cell level", "64"),
            ("十进制中最大的个位数是多少", "What is the largest decimal digit", "9"),
            ("九十减去十二是多少", "What is ninety minus twelve", "78"),
            (
                "汽车行驶60公里用2小时，平均每小时几公里",
                "A car travels 60 km in two hours. What is its average speed in km/h",
                "30",
            ),
            ("十张桌子每张四条腿共有几条腿", "Ten tables have four legs each. How many legs in total", "40"),
            ("两本各80页的书共多少页", "How many pages in two books of 80 pages each", "160"),
        ]
    ):
        cases.append(Case(f"zh{i}", "", zh + "？仅回答阿拉伯数字。", "", {}, answer=answer))
        cases.append(Case(f"en{i}", "", en + "? Reply with digits only.", "", {}, answer=answer))
    return cases


# Counts and binary decisions cannot have a fractional error, even below TOLERANCE.
_DISCRETE = {
    "rows",
    "unique_samples",
    "excess",
    "supported",
    "k",
    "at_risk",
    "events",
    "censored",
    "size",
    "overlap",
    "before",
    "after",
    "donors",
    "paired",
    "unpaired",
    "confounded",
    "count",
    "books",
    "n",
}


def check_table(expected: str, raw: bytes, *, exact_integers: bool = False) -> None:
    """Compare the complete unordered table. Only numerical cells tolerate rounding."""
    header, *truth = csv.reader(io.StringIO(expected))
    reader = csv.reader(io.StringIO(raw.decode("utf-8-sig")), strict=True)
    actual = next(reader, [])
    if sorted(actual) != sorted(header):
        raise ValueError(f"expected columns {header}, got {actual}")
    order = [actual.index(key) for key in header]
    for line in reader:
        if len(line) != len(header):
            raise ValueError("invalid column count")
        row = [line[i].strip() for i in order]
        for ref in truth:
            if all(
                cell_equal(x, y, key, exact_integers=exact_integers) for key, x, y in zip(header, ref, row, strict=True)
            ):
                truth.remove(ref)
                break
        else:
            raise ValueError(f"unexpected or duplicate row {row}")
    if truth:
        raise ValueError(f"missing rows {truth}")


def cell_equal(expected: str, actual: str, column: str = "", *, exact_integers: bool = False) -> bool:
    if expected == actual:
        return True
    if "_" in actual:
        return False
    try:
        if column in _DISCRETE or (exact_integers and expected.lstrip("-").isdecimal()):
            return Decimal(expected) == Decimal(actual)
        return math.isclose(float(expected), float(actual), rel_tol=0, abs_tol=TOLERANCE)
    except (ValueError, InvalidOperation):
        return False
