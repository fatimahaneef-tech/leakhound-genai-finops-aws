"""Writes leakhound.drawio (open at app.diagrams.net). Uses draw.io's built-in AWS 2021 icons."""

from xml.sax.saxutils import escape

ICON = "sketch=0;outlineConnect=0;fontColor=#232F3E;fillColor={c};strokeColor=#ffffff;dashed=0;verticalLabelPosition=bottom;verticalAlign=top;align=center;html=1;fontSize=12;fontStyle=0;aspect=fixed;shape=mxgraph.aws4.resourceIcon;resIcon=mxgraph.aws4.{r};"
GROUP = "rounded=1;whiteSpace=wrap;html=1;fillColor={f};strokeColor={s};verticalAlign=top;align=left;spacingLeft=12;fontStyle=1;fontSize=14;arcSize=4;"
EDGE = "edgeStyle=orthogonalEdgeStyle;rounded=1;html=1;strokeWidth=2;strokeColor={c};{d}endArrow=block;endFill=1;fontSize=11;"

cells, n = [], [1]


def nid():
    n[0] += 1
    return f"c{n[0]}"


def group(label, x, y, w, h, f, s):
    i = nid()
    cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="{GROUP.format(f=f, s=s)}" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="{w}" height="{h}" as="geometry"/></mxCell>')


def icon(label, res, color, x, y):
    i = nid()
    cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="{ICON.format(c=color, r=res)}" vertex="1" parent="1"><mxGeometry x="{x}" y="{y}" width="64" height="64" as="geometry"/></mxCell>')
    return i


def edge(a, b, color="#7D89A8", label="", dashed=False):
    i = nid()
    st = EDGE.format(c=color, d="dashed=1;" if dashed else "")
    cells.append(f'<mxCell id="{i}" value="{escape(label)}" style="{st}" edge="1" parent="1" source="{a}" target="{b}"><mxGeometry relative="1" as="geometry"/></mxCell>')


group("Your AWS account (every scanned region)", 20, 20, 1000, 150, "#F6F8FC", "#C9D2EA")
res = [("EBS volumes + snapshots", "elastic_block_store", "#7AA116"), ("EC2 + Elastic IPs", "ec2", "#ED7100"),
       ("NAT gateways", "vpc", "#8C4FFF"), ("Load balancers", "elastic_load_balancing", "#8C4FFF"),
       ("CloudWatch metrics", "cloudwatch", "#E7157B"), ("Cost Explorer", "cost_explorer", "#7AA116")]
rid = [icon(lbl, r, c, 60 + k * 160, 60) for k, (lbl, r, c) in enumerate(res)]

group("LeakHound (serverless)", 20, 220, 1000, 330, "#FFF6F2", "#FFB199")
sched = icon("EventBridge Scheduler", "eventbridge", "#E7157B", 60, 280)
scan = icon("Scanner Lambda (8 detectors + anomaly)", "lambda", "#ED7100", 300, 280)
ssm = icon("SSM signing secret", "systems_manager", "#E7157B", 60, 430)
outs = [icon("Amazon Bedrock summary", "bedrock", "#01A88D", 540, 260), icon("DynamoDB history", "dynamodb", "#C925D1", 700, 260),
        icon("S3 reports", "s3", "#7AA116", 860, 260)]
sns = icon("SNS email alert", "sns", "#E7157B", 540, 430)
api = icon("API Gateway /approve", "api_gateway", "#8C4FFF", 700, 430)
fix = icon("Approver Lambda (safe fixes)", "lambda", "#ED7100", 860, 430)

edge(sched, scan, "#F2542D")
for r in rid:
    edge(r, scan, dashed=True)
edge(ssm, scan, dashed=True)
for o in outs:
    edge(scan, o, "#F2542D")
edge(scan, sns, "#F2542D", "daily report")
edge(sns, api, "#1F9D55", "engineer clicks signed link")
edge(api, fix, "#1F9D55")
edge(fix, rid[0], "#1F9D55", "backup, then fix")

xml = ('<mxfile host="app.diagrams.net"><diagram name="LeakHound architecture"><mxGraphModel dx="1200" dy="800" grid="1" gridSize="10" '
       'guides="1" page="1" pageWidth="1100" pageHeight="620"><root><mxCell id="0"/><mxCell id="1" parent="0"/>' + "".join(cells) +
       "</root></mxGraphModel></diagram></mxfile>")
open("leakhound.drawio", "w").write(xml)
print("wrote leakhound.drawio with", len(cells), "cells")
