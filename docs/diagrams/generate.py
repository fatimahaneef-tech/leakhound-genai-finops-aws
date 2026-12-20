"""Draws the README diagrams with official AWS / tool icons.  pip install diagrams && python generate.py"""

from diagrams import Cluster, Diagram, Edge
from diagrams.aws.compute import EC2, Lambda
from diagrams.aws.cost import Budgets, CostExplorer
from diagrams.aws.database import Dynamodb
from diagrams.aws.devtools import XRay
from diagrams.aws.general import User
from diagrams.aws.integration import SNS, EventbridgeScheduler
from diagrams.aws.management import Cloudwatch, SystemsManagerParameterStore
from diagrams.aws.ml import Bedrock
from diagrams.aws.network import APIGateway, ElbApplicationLoadBalancer, NATGateway
from diagrams.aws.security import IAMRole
from diagrams.aws.storage import EBS, S3
from diagrams.onprem.ci import GithubActions
from diagrams.onprem.iac import Terraform
from diagrams.onprem.vcs import Github
from diagrams.programming.language import Python
from diagrams.saas.chat import Slack

GRAPH = {"fontsize": "26", "fontname": "Helvetica-Bold", "bgcolor": "white", "pad": "0.6", "nodesep": "0.75", "ranksep": "1.0", "labelloc": "t"}
NODE = {"fontsize": "15", "fontname": "Helvetica"}
CL = {"fontsize": "17", "fontname": "Helvetica-Bold", "style": "rounded", "margin": "22"}
ORANGE, BLUE, GREY, GREEN = "#F2542D", "#3A4FD6", "#7D89A8", "#1F9D55"

with Diagram("LeakHound: find, explain and safely fix AWS cost leaks", filename="architecture", show=False, direction="TB",
             graph_attr={**GRAPH, "splines": "spline", "ranksep": "0.9", "nodesep": "0.45"}, node_attr=NODE, outformat="png"):
    with Cluster("Your AWS account · every scanned region", graph_attr={**CL, "bgcolor": "#F6F8FC", "pencolor": "#C9D2EA"}):
        ebs = EBS("EBS volumes\n+ snapshots")
        targets = [ebs, EC2("EC2 instances\n+ Elastic IPs"), NATGateway("NAT gateways"),
                   ElbApplicationLoadBalancer("Load balancers"), Cloudwatch("CloudWatch\nmetrics"), CostExplorer("Cost Explorer\ndaily spend")]

    with Cluster("LeakHound · serverless, about $1/month", graph_attr={**CL, "bgcolor": "#FFF6F2", "pencolor": "#FFB199"}):
        sched = EventbridgeScheduler("EventBridge Scheduler\nweekdays 07:00")
        scanner = Lambda("Scanner Lambda\n8 detectors +\nspend anomaly")
        ssm = SystemsManagerParameterStore("SSM\nsigning secret")
        with Cluster("Outputs", graph_attr={**CL, "bgcolor": "#FFFFFF", "pencolor": "#FFD3C4"}):
            ai = Bedrock("Amazon Bedrock\nAI summary")
            db = Dynamodb("DynamoDB\nhistory")
            s3 = S3("S3\nreports")
            sns = SNS("SNS\nemail alert")
        with Cluster("One-click fixes", graph_attr={**CL, "bgcolor": "#F1FBF5", "pencolor": "#A7E3BF"}):
            api = APIGateway("API Gateway\n/approve")
            fixer = Lambda("Approver Lambda\nsafe fixes only")

    person = User("Engineer / FinOps")
    slack = Slack("Slack (optional)")

    sched >> Edge(color=ORANGE, penwidth="2.5") >> scanner
    targets >> Edge(color=GREY, style="dashed", label="") >> scanner
    ssm >> Edge(color=GREY, style="dotted") >> scanner
    scanner >> Edge(color=BLUE, penwidth="2") >> ai
    scanner >> Edge(color=ORANGE, penwidth="2") >> [db, s3, sns]
    sns >> Edge(color=ORANGE, penwidth="2", label="daily report") >> person
    scanner >> Edge(color=ORANGE, style="dotted") >> slack
    person >> Edge(color=GREEN, penwidth="2.5", label="signed link") >> api >> Edge(color=GREEN, penwidth="2.5") >> fixer
    fixer >> Edge(color=GREEN, penwidth="2.5", label="backup, then fix", constraint="false") >> ebs

with Diagram("Pipeline: from git push to a running cost guard", filename="pipeline", show=False, direction="LR",
             graph_attr={**GRAPH, "ranksep": "0.7"}, node_attr=NODE, outformat="png"):
    dev = Github("git push /\npull request")
    with Cluster("ci.yaml (every PR)", graph_attr={**CL, "bgcolor": "#F6F8FC", "pencolor": "#C9D2EA"}):
        lint = Python("ruff lint\n+ format")
        tests = Python("pytest: 19 tests\n(AWS simulated\nwith moto)")
        demo = Python("end-to-end\ndemo run")
        tf = Terraform("fmt · validate\n· tflint")
        sec = IAMRole("Checkov\nsecurity scan")
    with Cluster("deploy.yaml (manual, protected env)", graph_attr={**CL, "bgcolor": "#FFF6F2", "pencolor": "#FFB199"}):
        oidc = GithubActions("GitHub OIDC\n(no stored keys)")
        plan = Terraform("terraform plan")
        apply = Terraform("terraform apply")
        smoke = Lambda("smoke test:\ninvoke scanner")
    live = Budgets("Daily cost\nguard live")
    dev >> Edge(color=BLUE, penwidth="2") >> lint >> tests >> demo
    dev >> Edge(color=BLUE, penwidth="2") >> tf >> sec
    [demo, sec] >> Edge(color=GREY, style="dashed", label="green") >> oidc
    oidc >> Edge(color=ORANGE, penwidth="2") >> plan >> Edge(color=ORANGE, penwidth="2", label="approve") >> apply >> smoke >> live
