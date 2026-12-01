pipeline {
  agent any

  triggers {
    pollSCM('H/2 * * * *')
    cron('0 2 * * *')
  }

  environment {
    TAG = "${env.GIT_COMMIT ? env.GIT_COMMIT.take(7) : 'dev'}"
    REGISTRY = "${env.DOCKER_REGISTRY ?: 'localhost:5000'}"
    NAMESPACE = 'idea-validator'
  }

  stages {
    stage('Checkout') {
      steps {
        checkout scm
      }
    }

    stage('Build & Tag Images') {
      steps {
        sh '''
          for svc in gateway data orchestrator scouts tools kb analyst ideation validators scorer verdict critic agentops ui; do
            docker build -f services/$svc/Dockerfile -t ${REGISTRY}/idea-$svc:${TAG} .
          done
        '''
      }
    }

    stage('Push Images') {
      steps {
        sh './scripts/push_images.sh ${TAG} ${REGISTRY}'
      }
    }

    stage('Deploy to Cluster') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            kubectl apply -f k8s/00-namespace.yaml
            kubectl apply -f k8s/01-configmaps-secrets.yaml
            kubectl apply -f k8s/02-statefulsets.yaml
            kubectl apply -f k8s/03-deployments.yaml
            kubectl apply -f k8s/04-services-ingress-hpa.yaml
            kubectl apply -f k8s/05-networkpolicy.yaml
            for svc in gateway data-service orchestrator scouts tool-layer kb analyst ideation validators scorer verdict critic agentops ui; do
              img_name=$svc
              [ "$svc" = "data-service" ] && img_name=data
              [ "$svc" = "tool-layer" ] && img_name=tools
              kubectl set image deploy/$svc $svc=${REGISTRY}/idea-$img_name:${TAG} -n ${NAMESPACE} --record || true
            done
            kubectl rollout status deploy/gateway -n ${NAMESPACE} --timeout=120s
          '''
        }
      }
    }

    stage('Smoke Test') {
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh './scripts/smoke_test.sh ${NAMESPACE}'
        }
      }
    }

    stage('Nightly Full Evaluation') {
      when {
        triggeredBy 'TimerTrigger'
      }
      steps {
        withCredentials([file(credentialsId: 'kubeconfig', variable: 'KUBECONFIG')]) {
          sh '''
            kubectl delete job eval-harness -n ${NAMESPACE} --ignore-not-found
            kubectl apply -f k8s/06-cronjobs-jobs.yaml
            ./scripts/check_eval.sh ${NAMESPACE}
          '''
        }
      }
    }
  }

  post {
    failure {
      echo 'Pipeline failed, nothing promoted; use kubectl rollout undo if needed.'
    }
  }
}
